#!/usr/bin/env bash
#
# Build a self-contained Icon Mixer AppImage.
#
# Requires nothing but a network connection: uv, a standalone CPython and
# appimagetool are all fetched into build/ if they are not already there. The
# resulting AppImage bundles its own interpreter, so the end user needs neither
# Python nor uv.
#
#   ./packaging/build-appimage.sh
#
set -euo pipefail

PYTHON_VERSION="${PYTHON_VERSION:-3.13}"
ARCH="$(uname -m)"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${REPO_ROOT}/build"
TOOLS_DIR="${BUILD_DIR}/tools"
APPDIR="${BUILD_DIR}/AppDir"
DIST_DIR="${REPO_ROOT}/dist"
APP_ID="icon-mixer"

log()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m warn\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31merror\033[0m %s\n' "$*" >&2; exit 1; }

[ "${ARCH}" = "x86_64" ] || warn "Building on ${ARCH}; only x86_64 is tested."

mkdir -p "${TOOLS_DIR}" "${DIST_DIR}"

# --------------------------------------------------------------------------
# uv — use the system one if present, otherwise fetch a private copy.
# --------------------------------------------------------------------------
if command -v uv >/dev/null 2>&1; then
    UV="$(command -v uv)"
    log "Using uv from ${UV}"
else
    UV="${TOOLS_DIR}/uv"
    if [ ! -x "${UV}" ]; then
        log "Downloading uv"
        # The installer respects UV_INSTALL_DIR and needs no shell profile edits.
        curl -LsSf https://astral.sh/uv/install.sh |
            env UV_INSTALL_DIR="${TOOLS_DIR}" UV_NO_MODIFY_PATH=1 INSTALLER_NO_MODIFY_PATH=1 sh \
            >/dev/null || die "Could not install uv."
    fi
    log "Using bundled uv at ${UV}"
fi

VERSION="$(grep -m1 '^version' "${REPO_ROOT}/pyproject.toml" | cut -d'"' -f2)"
log "Icon Mixer ${VERSION}"

# --------------------------------------------------------------------------
# A standalone, relocatable CPython to live inside the AppImage.
# --------------------------------------------------------------------------
log "Fetching CPython ${PYTHON_VERSION}"
"${UV}" python install "${PYTHON_VERSION}" >/dev/null
PYTHON_SRC="$("${UV}" python find "${PYTHON_VERSION}")"
[ -x "${PYTHON_SRC}" ] || die "Could not locate a CPython ${PYTHON_VERSION} install."

# uv reports .../bin/python3; the distribution root is two levels up. It must be
# fully resolved: uv keeps a `cpython-3.13-...` symlink to the patch-versioned
# directory, and copying that symlink would leave the AppDir pointing back at
# the build machine's uv installation.
PYTHON_ROOT="$(realpath "$(dirname "${PYTHON_SRC}")/..")"
case "${PYTHON_ROOT}" in
    /usr/*|/bin|/sbin)
        die "uv selected the system Python at ${PYTHON_ROOT}. Set PYTHON_VERSION to a version uv can download (e.g. PYTHON_VERSION=3.13)."
        ;;
esac
log "Using standalone CPython at ${PYTHON_ROOT}"

# --------------------------------------------------------------------------
# Assemble the AppDir.
# --------------------------------------------------------------------------
log "Assembling AppDir"
rm -rf "${APPDIR}"
mkdir -p "${APPDIR}/usr"
cp -a "${PYTHON_ROOT}/." "${APPDIR}/usr/python"
# python-build-standalone ships a full toolchain we do not need at runtime.
rm -rf "${APPDIR}/usr/python/share" "${APPDIR}/usr/python/include"

# This copy belongs to the AppImage, not to uv, so drop the marker that stops
# anything being installed into it.
rm -f "${APPDIR}/usr/python/lib/python"*/EXTERNALLY-MANAGED

APPDIR_PYTHON="${APPDIR}/usr/python/bin/python3"
[ -x "${APPDIR_PYTHON}" ] || die "Copied interpreter is missing at ${APPDIR_PYTHON}."
[ -L "${APPDIR}/usr/python" ] && die "AppDir python is a symlink, not a copy."

log "Installing Icon Mixer and dependencies"
# Installed into the interpreter itself rather than a venv: a venv records
# absolute paths that break as soon as the AppImage is mounted elsewhere.
"${UV}" pip install \
    --python "${APPDIR_PYTHON}" \
    --no-cache \
    "${REPO_ROOT}" >/dev/null

SITE_PACKAGES="$("${APPDIR_PYTHON}" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
log "Site packages: ${SITE_PACKAGES#${APPDIR}}"

# --------------------------------------------------------------------------
# Prune. PySide6-Essentials still ships plenty this app never touches.
# --------------------------------------------------------------------------
log "Pruning unused components"
PYSIDE="${SITE_PACKAGES}/PySide6"
if [ -d "${PYSIDE}" ]; then
    # Qt modules the app does not import. QtSvg needs QtCore/QtGui/QtWidgets;
    # QtDBus and QtNetwork are kept because Qt platform plugins link them.
    for module in \
        Qt3D QtBluetooth QtCharts QtDataVisualization QtDesigner \
        QtHelp QtMultimedia QtNfc QtPdf QtPositioning \
        QtQml QtQuick QtQuick3D QtQuickControls2 QtQuickTest QtQuickWidgets \
        QtRemoteObjects QtScxml QtSensors QtSerialBus QtSerialPort QtSpatialAudio \
        QtSql QtStateMachine QtTest QtTextToSpeech QtUiTools QtWebChannel \
        QtWebEngine QtWebSockets
    do
        # Shared objects are named libQt6<Name>.so.6, so the "Qt" prefix has to
        # be dropped before matching — otherwise nothing is pruned at all.
        base="${module#Qt}"
        rm -rf "${PYSIDE}/${module}"* \
               "${PYSIDE}/Qt/lib/libQt6${base}"* \
               "${PYSIDE}/Qt/qml/${module}"* 2>/dev/null || true
    done
    rm -rf \
        "${PYSIDE}/Qt/qml" \
        "${PYSIDE}/Qt/translations" \
        "${PYSIDE}/Qt/libexec" \
        "${PYSIDE}/Designer"* \
        "${PYSIDE}/assistant"* \
        "${PYSIDE}/linguist"* \
        "${PYSIDE}/lupdate"* \
        "${PYSIDE}/lrelease"* \
        "${PYSIDE}/qmlls"* \
        "${PYSIDE}/examples" \
        "${PYSIDE}/glue" \
        "${PYSIDE}/include" \
        "${PYSIDE}/typesystems" \
        "${PYSIDE}/scripts" \
        2>/dev/null || true
    # Platform plugins for windowing systems that cannot occur here.
    rm -rf "${PYSIDE}/Qt/plugins/webview" \
           "${PYSIDE}/Qt/plugins/qmltooling" \
           "${PYSIDE}/Qt/plugins/sqldrivers" \
           "${PYSIDE}/Qt/plugins/multimedia" \
           2>/dev/null || true
fi

# Test suites and bytecode caches inside the bundled interpreter.
rm -rf "${APPDIR}/usr/python/lib/python"*/test \
       "${APPDIR}/usr/python/lib/python"*/idlelib \
       "${APPDIR}/usr/python/lib/python"*/tkinter \
       2>/dev/null || true

# Packaging machinery the running app never uses.
rm -rf "${SITE_PACKAGES}/pip" "${SITE_PACKAGES}/pip-"*.dist-info \
       "${SITE_PACKAGES}/setuptools" "${SITE_PACKAGES}/setuptools-"*.dist-info \
       "${SITE_PACKAGES}/pkg_resources" "${SITE_PACKAGES}/_distutils_hack" \
       2>/dev/null || true

# Every console script carries a shebang pointing at this build directory, so
# all of them are broken the moment the AppImage runs anywhere else. AppRun
# launches `python -m icon_mixer` instead, so none are needed — and shipping
# them would leak the build machine's paths.
# Symlinks too (idle3 -> idle3.13), or removing their targets leaves them dangling.
find "${APPDIR}/usr/python/bin" -maxdepth 1 \( -type f -o -type l \) \
     ! -name 'python*' -delete 2>/dev/null || true

# Records where the wheel was built from, i.e. the packager's source path.
rm -f "${SITE_PACKAGES}/icon_mixer-"*.dist-info/direct_url.json

# sysconfig bakes in the path the interpreter was compiled and staged at. It is
# only read when building C extensions, which never happens here, but it would
# otherwise publish the build machine's home directory to everyone who
# downloads the AppImage.
for datafile in "${APPDIR}/usr/python/lib/python"*/_sysconfigdata_*.py; do
    [ -f "${datafile}" ] || continue
    sed -i "s|${PYTHON_ROOT}|/usr/python|g; s|${REPO_ROOT}|/build|g" "${datafile}"
done

find "${APPDIR}/usr/python" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "${APPDIR}/usr/python" -name '*.pyc' -delete 2>/dev/null || true

# --------------------------------------------------------------------------
# AppImage metadata.
# --------------------------------------------------------------------------
log "Adding launcher and metadata"
install -m 755 "${REPO_ROOT}/packaging/AppRun" "${APPDIR}/AppRun"
install -m 644 "${REPO_ROOT}/packaging/${APP_ID}.desktop" "${APPDIR}/${APP_ID}.desktop"
install -m 644 "${REPO_ROOT}/packaging/${APP_ID}.svg" "${APPDIR}/${APP_ID}.svg"

# appimagetool also expects the icon in the usual hicolor location.
install -Dm644 "${REPO_ROOT}/packaging/${APP_ID}.svg" \
    "${APPDIR}/usr/share/icons/hicolor/scalable/apps/${APP_ID}.svg"
install -Dm644 "${REPO_ROOT}/packaging/${APP_ID}.desktop" \
    "${APPDIR}/usr/share/applications/${APP_ID}.desktop"

# --------------------------------------------------------------------------
# Sanity check the AppDir before wrapping it up.
# --------------------------------------------------------------------------
# Importing proves little: pruning breaks things at load time, not import time.
# Build a real QApplication, render an SVG and open the main window offscreen.
log "Checking the bundle"
env -u PYTHONPATH -u PYTHONHOME QT_QPA_PLATFORM=offscreen \
    "${APPDIR_PYTHON}" - <<'PY' || die "The bundled application does not run."
import icon_mixer
from PySide6.QtWidgets import QApplication
from PySide6.QtSvg import QSvgRenderer

app = QApplication([])
renderer = QSvgRenderer()
assert renderer.load(bytes(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8">'
    '<rect width="8" height="8"/></svg>', "utf-8"
)), "the bundled Qt cannot render SVG"

from icon_mixer.ui.main_window import MainWindow

window = MainWindow()
window.show()
app.processEvents()
print(f"  Icon Mixer {icon_mixer.__version__} runs: "
      f"{len(window.library)} theme(s), {len(window.library.icon_names()):,} icons")
window.loader.shutdown()
PY

# A bundle that still names the build machine is not portable — a stale absolute
# path means something will break, or leak, on someone else's computer.
log "Checking for build-machine paths"
LEAKS="$(grep -rIl -e "${HOME}" -e "${REPO_ROOT}" "${APPDIR}" 2>/dev/null || true)"
if [ -n "${LEAKS}" ]; then
    printf '%s\n' "${LEAKS}" | sed 's|^|  |' >&2
    die "The AppDir still references the build machine (listed above)."
fi

if [ -L "${APPDIR}/usr/python" ] || find "${APPDIR}" -xtype l | grep -q .; then
    find "${APPDIR}" -xtype l | sed 's|^|  |' >&2
    die "The AppDir contains symlinks that dangle outside the bundle."
fi

# --------------------------------------------------------------------------
# appimagetool.
# --------------------------------------------------------------------------
APPIMAGETOOL="${TOOLS_DIR}/appimagetool-${ARCH}.AppImage"
if [ ! -x "${APPIMAGETOOL}" ]; then
    log "Downloading appimagetool"
    curl -L --fail --progress-bar -o "${APPIMAGETOOL}" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${ARCH}.AppImage" ||
        die "Could not download appimagetool."
    chmod +x "${APPIMAGETOOL}"
fi

OUTPUT="${DIST_DIR}/Icon_Mixer-${VERSION}-${ARCH}.AppImage"
log "Building ${OUTPUT##*/}"
rm -f "${OUTPUT}"

# --appimage-extract-and-run avoids needing FUSE on the build machine.
ARCH="${ARCH}" "${APPIMAGETOOL}" --appimage-extract-and-run \
    --no-appstream "${APPDIR}" "${OUTPUT}" >/dev/null 2>&1 ||
    ARCH="${ARCH}" "${APPIMAGETOOL}" --appimage-extract-and-run \
        "${APPDIR}" "${OUTPUT}" ||
    die "appimagetool failed."

chmod +x "${OUTPUT}"
log "Done: ${OUTPUT} ($(du -h "${OUTPUT}" | cut -f1))"
