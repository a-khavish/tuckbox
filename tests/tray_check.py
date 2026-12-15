#!/usr/bin/env python3
"""Stand up a fake tray host and check tuckbox really registers with it.

Implements just enough of org.kde.StatusNotifierWatcher to accept an item,
then reads the item's properties and menu back over D-Bus and exercises
Activate and the Quit menu entry.
"""

import subprocess
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gio, GLib  # noqa: E402

WATCHER_XML = """
<node>
  <interface name="org.kde.StatusNotifierWatcher">
    <method name="RegisterStatusNotifierItem">
      <arg name="service" type="s" direction="in"/>
    </method>
    <property name="RegisteredStatusNotifierItems" type="as" access="read"/>
    <property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
    <property name="ProtocolVersion" type="i" access="read"/>
    <signal name="StatusNotifierItemRegistered"><arg type="s"/></signal>
  </interface>
</node>
"""

results = {"registered": None, "props": {}, "menu": [], "activated": False}
loop = GLib.MainLoop()
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
daemon = None
failures = []


def ok(label, condition, detail=""):
    mark = "PASS" if condition else "FAIL"
    if not condition:
        failures.append(label)
    print(f"  [{mark}] {label}" + (f"  — {detail}" if detail else ""), flush=True)


def on_call(_conn, _sender, _path, _iface, method, params, invocation):
    if method == "RegisterStatusNotifierItem":
        service = params.unpack()[0]
        results["registered"] = service
        print(f"\n  watcher received RegisterStatusNotifierItem({service})",
              flush=True)
        invocation.return_value(None)
        GLib.timeout_add(600, interrogate, service)
        return
    invocation.return_value(None)


def on_get(_conn, _sender, _path, _iface, prop):
    values = {
        "RegisteredStatusNotifierItems": GLib.Variant(
            "as", [results["registered"]] if results["registered"] else []
        ),
        "IsStatusNotifierHostRegistered": GLib.Variant("b", True),
        "ProtocolVersion": GLib.Variant("i", 0),
    }
    return values.get(prop)


def interrogate(service):
    print("\n--- reading the item's properties ---", flush=True)
    for prop in ("Id", "Title", "Status", "Category", "IconName",
                 "IconThemePath", "Menu", "ItemIsMenu"):
        try:
            reply = bus.call_sync(
                service, "/StatusNotifierItem",
                "org.freedesktop.DBus.Properties", "Get",
                GLib.Variant("(ss)", ("org.kde.StatusNotifierItem", prop)),
                GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 3000, None,
            )
            value = reply.unpack()[0]
            results["props"][prop] = value
            print(f"    {prop:<16} {value!r}", flush=True)
        except GLib.Error as exc:
            print(f"    {prop:<16} ERROR {exc.message}", flush=True)

    print("\n--- reading the menu (com.canonical.dbusmenu GetLayout) ---",
          flush=True)
    try:
        reply = bus.call_sync(
            service, "/MenuBar", "com.canonical.dbusmenu", "GetLayout",
            GLib.Variant("(iias)", (0, -1, [])),
            GLib.VariantType("(u(ia{sv}av))"), Gio.DBusCallFlags.NONE, 3000, None,
        )
        revision, layout = reply.unpack()
        _root_id, _root_props, children = layout
        for child in children:
            child_id, props, _ = child
            label = props.get("label", props.get("type", "?"))
            results["menu"].append((child_id, label))
            print(f"    id={child_id}  {label}", flush=True)
        print(f"    (revision {revision})", flush=True)
    except GLib.Error as exc:
        print(f"    GetLayout ERROR {exc.message}", flush=True)

    print("\n--- calling Activate (a left click on the icon) ---", flush=True)
    try:
        bus.call_sync(
            service, "/StatusNotifierItem", "org.kde.StatusNotifierItem",
            "Activate", GLib.Variant("(ii)", (0, 0)),
            None, Gio.DBusCallFlags.NONE, 3000, None,
        )
        results["activated"] = True
        print("    Activate returned cleanly", flush=True)
    except GLib.Error as exc:
        print(f"    Activate ERROR {exc.message}", flush=True)

    GLib.timeout_add(2500, check_window, service)
    return False


def check_window(service):
    out = subprocess.run(
        ["xdotool", "search", "--onlyvisible", "--name", "tuckbox"],
        capture_output=True, text=True,
    )
    windows = [w for w in out.stdout.split() if w]
    print(f"\n--- after Activate: {len(windows)} visible tuckbox window(s) ---",
          flush=True)

    quit_id = next((i for i, label in results["menu"] if "Quit" in str(label)), None)
    if quit_id is not None:
        print(f"\n--- clicking menu item {quit_id} (Quit) ---", flush=True)
        try:
            bus.call_sync(
                service, "/MenuBar", "com.canonical.dbusmenu", "Event",
                GLib.Variant("(isvu)", (quit_id, "clicked",
                                        GLib.Variant("s", ""), 0)),
                None, Gio.DBusCallFlags.NONE, 3000, None,
            )
            print("    Event returned cleanly", flush=True)
        except GLib.Error as exc:
            print(f"    Event ERROR {exc.message}", flush=True)

    GLib.timeout_add(2500, finish, windows)
    return False


def finish(windows):
    print("\n=== results ===", flush=True)
    ok("item registered with the watcher", results["registered"] is not None,
       str(results["registered"]))
    ok("Id is tuckbox", results["props"].get("Id") == "tuckbox")
    ok("Status is Active", results["props"].get("Status") == "Active")
    ok("Category is ApplicationStatus",
       results["props"].get("Category") == "ApplicationStatus")
    ok("Menu points at /MenuBar", results["props"].get("Menu") == "/MenuBar")
    ok("icon name is set", bool(results["props"].get("IconName")),
       str(results["props"].get("IconName")))
    ok("menu has entries", len(results["menu"]) >= 3,
       f"{len(results['menu'])} items")
    ok("menu offers Quit",
       any("Quit" in str(lbl) for _, lbl in results["menu"]))
    ok("Activate was accepted", results["activated"])
    ok("Activate opened the picker", len(windows) >= 1,
       f"{len(windows)} window(s)")

    alive = daemon.poll() is None if daemon else False
    ok("Quit menu item stopped the daemon", not alive,
       "still running" if alive else "exited")

    if daemon and daemon.poll() is None:
        daemon.terminate()

    print(f"\n{len(failures)} failure(s)" if failures else "\nall checks passed",
          flush=True)
    loop.quit()
    return False


def main():
    global daemon

    info = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML).interfaces[0]
    bus.register_object("/StatusNotifierWatcher", info, on_call, on_get, None)
    Gio.bus_own_name_on_connection(
        bus, "org.kde.StatusNotifierWatcher",
        Gio.BusNameOwnerFlags.NONE, None, None,
    )
    print("mock StatusNotifierWatcher is up", flush=True)

    daemon = subprocess.Popen(
        [sys.executable, "bin/tuckbox", "daemon"],
        cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print(f"started tuckbox daemon (pid {daemon.pid})", flush=True)

    def give_up():
        if results["registered"] is None:
            print("\n  TIMEOUT: nothing registered with the watcher", flush=True)
            failures.append("registration")
            if daemon.poll() is None:
                daemon.terminate()
            loop.quit()
        return False

    GLib.timeout_add(20000, give_up)
    loop.run()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
