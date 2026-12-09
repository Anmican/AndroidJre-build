/*
 * Compatibility stub for OpenJDK's libawt_xawt.so on headless Android.
 *
 * OpenJDK is configured with --enable-headless-only=yes (no X11/Wayland stack on Android),
 * so Java AWT toolkit loading is redirected to libawt_headless.so while keeping a tiny
 * libawt_xawt.so linked against libawt_headless.so for libraries or mods that probe it.
 */
__attribute__((visibility("default"))) void android_awt_xawt_stub(void) {}
