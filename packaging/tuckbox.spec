Name:           tuckbox
Version:        1.0.0
Release:        1%{?dist}
Summary:        Searchable snippet library with a global hotkey picker

License:        MIT
URL:            https://github.com/khavishauckaloo/tuckbox
Source0:        %{url}/archive/refs/tags/v%{version}.tar.gz#/%{name}-%{version}.tar.gz

BuildArch:      noarch
BuildRequires:  python3-devel
Requires:       python3 >= 3.10
Requires:       python3-gobject
Requires:       gtk4
Recommends:     wl-clipboard
Recommends:     python3-openpyxl
Recommends:     libnotify
Suggests:       ydotool

%description
Tuckbox keeps the short text you retype - signatures, addresses, account
numbers, commands, emoji, templates and small files - and puts it one key
combination away. Press the hotkey in any application, type part of what
you want, and it goes on your clipboard, or straight into the window you
were using.

Entries are stored in a single SQLite file on your own machine. Tuckbox
has no account, no sync and makes no network connections.

%prep
%autosetup

%install
mkdir -p %{buildroot}%{python3_sitelib}
cp -r tuckbox %{buildroot}%{python3_sitelib}/tuckbox
find %{buildroot}%{python3_sitelib}/tuckbox -name '__pycache__' \
     -prune -exec rm -rf {} + || true

mkdir -p %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/tuckbox <<'LAUNCH'
#!/usr/bin/env python3
import sys
from tuckbox.cli import main
sys.exit(main())
LAUNCH
chmod 0755 %{buildroot}%{_bindir}/tuckbox

mkdir -p %{buildroot}%{_datadir}/applications
install -m 0644 packaging/io.tuckbox.Tuckbox.desktop \
    %{buildroot}%{_datadir}/applications/
sed -i 's|^Exec=.*|Exec=tuckbox manage|' \
    %{buildroot}%{_datadir}/applications/io.tuckbox.Tuckbox.desktop

mkdir -p %{buildroot}%{_datadir}/icons/hicolor/scalable/apps
PYTHONPATH=%{_builddir}/%{name}-%{version} python3 - \
    %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/io.tuckbox.Tuckbox.svg <<'ICON'
import sys
from tuckbox import integration
with open(sys.argv[1], "w") as fh:
    fh.write(integration.ICON_SVG)
ICON

# Tells the in-app uninstaller to point at dnf instead of pip.
mkdir -p %{buildroot}%{_datadir}/tuckbox
echo rpm > %{buildroot}%{_datadir}/tuckbox/install-method

%files
%license LICENSE
%doc README.md
%{_bindir}/tuckbox
%{python3_sitelib}/tuckbox/
%{_datadir}/applications/io.tuckbox.Tuckbox.desktop
%{_datadir}/icons/hicolor/scalable/apps/io.tuckbox.Tuckbox.svg
%{_datadir}/tuckbox/install-method

%changelog
* Mon Dec 15 2026 Khavish Auckaloo <301292531+a-khavish@users.noreply.github.com> - 1.0.0-1
- First release.
