//! Who the running app is for the Windows taskbar. The installer gives the shortcuts this identity
//! (the bundle identifier); the app has to say the same one, or the taskbar takes the open window and
//! the pinned shortcut for two programs: the pin stays beside the window (the owner, 23.12.2026).

/// The same as "identifier" in tauri.conf.json.
pub const ID: &str = "app.maatik.desktop";

#[link(name = "shell32")]
extern "system" {
    fn SetCurrentProcessExplicitAppUserModelID(id: *const u16) -> i32;
}

/// Call before the first window opens. False: Windows refused, and the app works as before.
pub fn identify() -> bool {
    let id: Vec<u16> = ID.encode_utf16().chain([0]).collect();
    unsafe { SetCurrentProcessExplicitAppUserModelID(id.as_ptr()) >= 0 }
}

// Run by build-desktop without building the whole app: rustc --test src/taskbar.rs
#[cfg(test)]
mod tests {
    #[link(name = "shell32")]
    extern "system" {
        fn GetCurrentProcessExplicitAppUserModelID(id: *mut *mut u16) -> i32;
    }

    #[test]
    fn windows_knows_the_app_by_the_installers_identity() {
        assert!(include_str!("../tauri.conf.json").contains(&format!("\"identifier\": \"{}\"", super::ID)));
        assert!(super::identify());
        let mut p: *mut u16 = std::ptr::null_mut();
        assert!(unsafe { GetCurrentProcessExplicitAppUserModelID(&mut p) } >= 0);
        let said: Vec<u16> = (0..).map(|i| unsafe { *p.add(i) }).take_while(|c| *c != 0).collect();
        assert_eq!(String::from_utf16(&said).unwrap(), super::ID);
    }
}
