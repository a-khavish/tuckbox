"""Tray icon, implemented as a StatusNotifierItem over D-Bus.

GTK4 removed Gtk.StatusIcon and has no replacement, and the usual stand-in,
libayatana-appindicator, links against GTK3 - two GTK versions cannot share
one process. So this speaks the StatusNotifierItem and DBusMenu protocols
directly through Gio.DBus, with no extra dependency at all.

Support varies and the app says so rather than guessing:
  KDE Plasma            native
  waybar, Waybar-likes  via their tray module
  XFCE, LXQt, Cinnamon  native
  GNOME                 needs the AppIndicator extension
"""

from __future__ import annotations

import os
from collections.abc import Callable

from gi.repository import Gio, GLib

from . import integration

WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"

ITEM_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="ContextMenu">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Scroll">
      <arg name="delta" type="i" direction="in"/>
      <arg name="orientation" type="s" direction="in"/>
    </method>
    <signal name="NewIcon"/>
    <signal name="NewStatus">
      <arg name="status" type="s"/>
    </signal>
    <signal name="NewToolTip"/>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
  </interface>
</node>
"""

# id, label, action key. 0 is the invisible root.
MENU_ITEMS = [
    (1, "Open picker", "pick"),
    (2, "Library…", "manage"),
    (3, "-", None),
    (4, "Quit tuckbox", "quit"),
]


def watcher_present(connection: Gio.DBusConnection | None = None) -> bool:
    """Is anything on this session willing to display a tray icon?"""
    try:
        conn = connection or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = conn.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus", "NameHasOwner",
            GLib.Variant("(s)", (WATCHER_NAME,)),
            GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 2000, None,
        )
        return bool(reply.unpack()[0])
    except GLib.Error:
        return False


def host_hint() -> str:
    """One line on what the current desktop will do with a tray icon."""
    desktop = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    if watcher_present():
        return "A tray host is running, so the icon will appear."
    if "gnome" in desktop:
        return (
            "GNOME has no tray by default — install the AppIndicator "
            "extension to see the icon."
        )
    return (
        "No tray host found on this session. On wlroots compositors enable "
        "your bar's tray module (waybar: \"tray\")."
    )


class TrayIcon:
    """A StatusNotifierItem that stays registered across panel restarts."""

    def __init__(
        self,
        on_activate: Callable[[], None],
        on_manage: Callable[[], None],
        on_quit: Callable[[], None],
    ):
        self.on_activate = on_activate
        self.on_manage = on_manage
        self.on_quit = on_quit

        self.connection: Gio.DBusConnection | None = None
        self.bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self._name_id = 0
        self._watch_id = 0
        self._item_reg = 0
        self._menu_reg = 0
        self._registered = False
        self.last_error: str | None = None

    # ------------------------------------------------------------- startup

    def start(self) -> bool:
        """Export the objects and register with the watcher. False on failure."""
        try:
            self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as exc:
            self.last_error = f"no session bus: {exc.message}"
            return False

        try:
            item_info = Gio.DBusNodeInfo.new_for_xml(ITEM_XML).interfaces[0]
            menu_info = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
            self._item_reg = self.connection.register_object(
                ITEM_PATH, item_info, self._item_call, self._item_get, None
            )
            self._menu_reg = self.connection.register_object(
                MENU_PATH, menu_info, self._menu_call, self._menu_get, None
            )
        except GLib.Error as exc:
            self.last_error = f"could not export the tray objects: {exc.message}"
            return False

        self._name_id = Gio.bus_own_name_on_connection(
            self.connection, self.bus_name,
            Gio.BusNameOwnerFlags.NONE, None, None,
        )

        # Re-register whenever a panel appears, so restarting the bar (or
        # logging in before it has started) doesn't lose the icon.
        self._watch_id = Gio.bus_watch_name_on_connection(
            self.connection, WATCHER_NAME, Gio.BusNameWatcherFlags.NONE,
            lambda *_: self._register_with_watcher(),
            lambda *_: setattr(self, "_registered", False),
        )
        # No explicit register here: bus_watch_name fires name-appeared
        # immediately when the watcher is already on the bus, and later if a
        # panel starts after us. Calling it here too registers twice.
        return True

    def _register_with_watcher(self) -> None:
        if self.connection is None:
            return

        def done(conn, result):
            try:
                conn.call_finish(result)
                self._registered = True
                self.last_error = None
            except GLib.Error as exc:
                self._registered = False
                self.last_error = exc.message

        self.connection.call(
            WATCHER_NAME, WATCHER_PATH, WATCHER_NAME,
            "RegisterStatusNotifierItem",
            GLib.Variant("(s)", (self.bus_name,)),
            None, Gio.DBusCallFlags.NONE, 5000, None, done,
        )

    def stop(self) -> None:
        if self._watch_id:
            Gio.bus_unwatch_name(self._watch_id)
            self._watch_id = 0
        if self._name_id:
            Gio.bus_unown_name(self._name_id)
            self._name_id = 0
        if self.connection is not None:
            for reg in (self._item_reg, self._menu_reg):
                if reg:
                    self.connection.unregister_object(reg)
            self._item_reg = self._menu_reg = 0
        self._registered = False

    @property
    def registered(self) -> bool:
        return self._registered

    # ---------------------------------------------------- item interface

    def _item_get(self, _conn, _sender, _path, _iface, prop):
        icon_dir = str(integration.ICON_DIR)
        icon = (integration.ICON_NAME if integration.ICON_FILE.is_file()
                else integration.FALLBACK_ICON_NAME)
        values = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "tuckbox"),
            "Title": GLib.Variant("s", "tuckbox"),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("i", 0),
            "IconName": GLib.Variant("s", icon),
            "IconThemePath": GLib.Variant("s", icon_dir),
            "OverlayIconName": GLib.Variant("s", ""),
            "AttentionIconName": GLib.Variant("s", ""),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", MENU_PATH),
            "ToolTip": GLib.Variant(
                "(sa(iiay)ss)",
                (icon, [], "tuckbox", "Snippet library — click to search"),
            ),
        }
        return values.get(prop)

    def _item_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        if method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(self._safely, self.on_activate)
        elif method == "ContextMenu":
            pass  # the host draws the DBusMenu itself
        elif method == "Scroll":
            pass
        invocation.return_value(None)

    @staticmethod
    def _safely(callback) -> bool:
        try:
            callback()
        except Exception:  # noqa: BLE001 - a tray click must never kill the app
            pass
        return False

    # ---------------------------------------------------- menu interface

    @staticmethod
    def _item_props(label: str) -> dict:
        if label == "-":
            return {"type": GLib.Variant("s", "separator")}
        return {
            "label": GLib.Variant("s", label),
            "enabled": GLib.Variant("b", True),
            "visible": GLib.Variant("b", True),
        }

    def _layout(self) -> tuple:
        """The menu as a plain tuple matching (ia{sv}av).

        Only the `av` children are wrapped as Variants - a nested struct
        member has to stay a Python tuple, or building the reply raises and
        the caller just sees a timeout.
        """
        children = [
            GLib.Variant("(ia{sv}av)", (item_id, self._item_props(label), []))
            for item_id, label, _action in MENU_ITEMS
        ]
        root_props = {"children-display": GLib.Variant("s", "submenu")}
        return (0, root_props, children)

    def _menu_get(self, _conn, _sender, _path, _iface, prop):
        values = {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", [str(integration.ICON_DIR)]),
        }
        return values.get(prop)

    def _menu_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        if method == "GetLayout":
            invocation.return_value(
                GLib.Variant("(u(ia{sv}av))", (1, self._layout()))
            )
            return

        if method == "GetGroupProperties":
            wanted = set(params.unpack()[0])
            rows = [
                (item_id, self._item_props(label))
                for item_id, label, _action in MENU_ITEMS
                if not wanted or item_id in wanted
            ]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (rows,)))
            return

        if method == "GetProperty":
            item_id, name = params.unpack()
            for candidate, label, _action in MENU_ITEMS:
                if candidate == item_id:
                    value = self._item_props(label).get(name)
                    invocation.return_value(
                        GLib.Variant("(v)", (value or GLib.Variant("s", ""),))
                    )
                    return
            invocation.return_value(GLib.Variant("(v)", (GLib.Variant("s", ""),)))
            return

        if method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
            return

        if method == "Event":
            item_id, event_id = params.unpack()[:2]
            if event_id == "clicked":
                self._dispatch(item_id)
            invocation.return_value(None)
            return

        invocation.return_value(None)

    def _dispatch(self, item_id: int) -> None:
        actions = {
            "pick": self.on_activate,
            "manage": self.on_manage,
            "quit": self.on_quit,
        }
        for candidate, _label, action in MENU_ITEMS:
            if candidate == item_id and action:
                GLib.idle_add(self._safely, actions[action])
                return
