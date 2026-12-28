<img src="assets/logo.png" alt="" width="96">

# LokPix IPA Generator

A small Windows app that packages a compiled iOS `.app` bundle into an `.ipa` file, then signs it with your Apple ID and installs it on your iPhone. No Mac and no Python needed.

It is made for people who build their iOS app somewhere else, for example on a cloud CI service, and get a zipped `.app` back.

![The first page, where you drop your app](docs/start.png)

![A demo app that is ready to install](docs/screenshot.png)

## Download

Get it from the **[releases page](https://github.com/lokmenmessabhia/lokpix-ipa-generator/releases/latest)**:

| File | What it is |
| --- | --- |
| `LokPix-IPA-Generator-…-setup.exe` | Installer. Adds a Start menu entry and an uninstaller. Needs no administrator password. |
| `LokPix-IPA-Generator-…-portable.exe` | One file. Double-click to run, nothing is installed. |

For 64-bit Windows 10 and 11.

**Windows may show a SmartScreen warning**, because the files are not code-signed. To continue, choose **More info**, then **Run anyway**. To check your download first, compare its SHA-256 with `SHA256SUMS.txt` on the release page:

```powershell
Get-FileHash .\LokPix-IPA-Generator-1.1.0-setup.exe
```

## What it does not do

- **It does not compile iOS projects.** You need an `.app` that is already built for a real iPhone. A Simulator build can be packaged, but it will not run on an iPhone; the app warns you.
- **The `.ipa` file it saves is not signed.** Signing happens when you install it on an iPhone, with **Install on iPhone** or with another signing tool.
- It does not get around Apple's limits. See [Install on an iPhone](#install-on-an-iphone).
- It does not check that your app works, and it does not upload to the App Store.

## Use the app

1. Drop a zipped `.app`, an `.app` folder or a finished `.ipa` on the window. You can also use **Choose a file** (`Ctrl+O`) or **Choose a folder** (`Ctrl+Shift+O`).
2. The `.ipa` is saved next to what you chose. If one is already there, you are asked before it is replaced.
3. You see the app's name, version, bundle ID, minimum iOS and contents.
4. The panel on the right shows the connected iPhone: model, iOS version, battery, storage, Developer Mode, serial number, IMEI and UDID. It is read over the cable and stays on your computer. "Battery health" is calculated from the battery's own data, so it can differ a little from the number in Settings.
5. Click **Install on iPhone** to sign and install it, or **Show in folder** to see the file.

## Install on an iPhone

You need a USB cable, an Apple ID, and the Apple driver for Windows, which comes with [iTunes](https://www.apple.com/itunes/).

1. Connect the iPhone, unlock it, and tap **Trust** if it asks.
2. Click **Install on iPhone**, enter your Apple ID and password, then the code that Apple sends you.
3. On the iPhone, open **Settings > General > VPN & Device Management**, tap your Apple ID, then **Trust**.
4. On iOS 16 or newer, Developer Mode must be on. If the panel says it is off, click **Turn on Developer Mode**.

**Developer Mode.** If the iPhone has a passcode, Apple does not let a computer turn it on. LokPix then makes the switch visible in **Settings > Privacy & Security** and shows you the steps to finish on the iPhone. Without a passcode, LokPix turns it on, the iPhone restarts, and you confirm it there. It lowers some of the iPhone's protection, so turn it off when you no longer need it.

**Apple's limits.** With a free Apple ID, the app stops opening after 7 days and must be installed again: drop the same `.ipa` on the window. You can only have a few such apps at once, and only register a few new ones each week. The installed app gets your team's ID added to its bundle ID, so it is separate from an App Store copy.

**Please read this before you use it:**

- This uses the sign-in and developer services that Apple made for its own tools. Apple does not document them for others and can change them at any time, so this feature can stop working. There may be some risk to the account. A second Apple ID is safer than your main one.
- Your password goes only to Apple. It is not saved, so you enter it each time.
- Apple's sign-in needs device data that Windows cannot make. It comes from a helper server, `ani.iloader.app`, run by the author of isideload. That server gets a random device identifier and Apple's setup data for it, and like any server it sees your IP address. It does not get your Apple ID or password.
- A signing key and the device identity are kept in Windows Credential Manager, under names that contain `LokPix IPA Generator`. You can delete them there.
- If the Apple ID already has the most certificates Apple allows, you are asked before one is removed. Apps signed with a removed certificate stop opening.

## Use the command line

The command line makes the `.ipa`; it does not sign or install. It needs Python 3.8 or newer and nothing else. It also runs on macOS and Linux.

```powershell
git clone https://github.com/lokmenmessabhia/lokpix-ipa-generator
cd lokpix-ipa-generator
python -m pip install .
lokpix-ipa Demo.app.zip
```

Or run it without installing: `python ipaconverter.py Demo.app.zip`

```text
Input : D:\Builds\Demo.app.zip
App   : Demo.app  Demo Notes 2.4.1 (37) [com.example.demonotes, iOS 15.0+]
Packed: 8 files, 3 executables, 5 folders, 4.2 MB
Output: D:\Builds\Demo.ipa (4.2 MB)
```

| Option | Meaning |
| --- | --- |
| `-o`, `--output PATH` | The `.ipa` file to write, or a folder to put it in |
| `-q`, `--quiet` | Print nothing on success |
| `--version` | Show the version |

The command line replaces an existing `.ipa` **without asking**. It returns 0 on success and 1 on an error.

## What is inside the .ipa

- The app is placed in `Payload/<Name>.app/`, as iOS tools expect.
- Unix permissions are written even on Windows. A file is executable if the zip says so, if it is an iOS program file (Mach-O), or if `Info.plist` names it as the main program.
- Symbolic links stored in the zip are kept.
- `__MACOSX`, `.DS_Store` and entries that point outside the zip are left out.

If you import a folder on Windows, scripts lose their executable mark, because Windows does not store it. Import the original zip to keep it.

## Build from source

You need Windows, Python 3.11 or newer, [Rust](https://rustup.rs) with the `x86_64-pc-windows-gnu` toolchain, and a MinGW-w64 C compiler such as [WinLibs](https://winlibs.com) on your `PATH`. Install [Inno Setup 6](https://jrsoftware.org/isinfo.php) too if you want the installer.

```powershell
python -m pip install pyinstaller pillow tkinterdnd2
python -m unittest discover tests
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

The results are in `dist`. To run the window straight from the source, use `python ipaconverter_gui.py`. The iPhone part is a small Rust program in `installer-helper`.

## Problems

Please [open an issue](https://github.com/lokmenmessabhia/lokpix-ipa-generator/issues) and include the exact error message.

## Thanks

Signing and installing is built on [isideload](https://github.com/nab138/isideload) (MIT), [idevice](https://github.com/jkcoxson/idevice) (MIT) and [apple-codesign-quick](https://tangled.org/dadoum.zone/apple-crates) (MPL-2.0). All licences are in `THIRD-PARTY-LICENSES.txt` on the release page.

LokPix IPA Generator is not affiliated with Apple.

## Licence

[MIT](LICENSE). You may use, change and share the code if you keep the copyright notice. The included libraries keep their own licences. The LokPix name and logo are not covered by the MIT licence.
