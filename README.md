<img src="assets/logo.png" alt="" width="96">

# LokPix IPA Generator

A small Windows app that packages a compiled iOS `.app` bundle into an `.ipa` file. No Mac and no Python needed.

It is made for people who build their iOS app somewhere else, for example on a cloud CI service, and get a zipped `.app` back.

![LokPix IPA Generator after packaging a demo app](docs/screenshot.png)

## Download

Get it from the **[releases page](https://github.com/lokmenmessabhia/lokpix-ipa-generator/releases/latest)**:

| File | What it is |
| --- | --- |
| `LokPix-IPA-Generator-…-setup.exe` | Installer. Adds a Start menu entry and an uninstaller. Needs no administrator password. |
| `LokPix-IPA-Generator-…-portable.exe` | One file. Double-click to run, nothing is installed. |

For 64-bit Windows 10 and 11.

**Windows may show a SmartScreen warning**, because the files are not code-signed. To continue, choose **More info**, then **Run anyway**. To check your download first, compare its SHA-256 with `SHA256SUMS.txt` on the release page:

```powershell
Get-FileHash .\LokPix-IPA-Generator-1.0.0-setup.exe
```

## What it does not do

- **It does not compile iOS projects.** You need an `.app` that is already built for a real iPhone. A Simulator build can be packaged, but it will not run on an iPhone; the app warns you.
- **It does not sign anything.** An unsigned `.ipa` must be signed before an iPhone will install it, for example with [Sideloadly](https://sideloadly.io) and your Apple ID. With a free Apple ID, the installed app stops opening after 7 days and must be signed again.
- It does not check that your app works, and it does not upload to the App Store.

## Use the app

1. Click **Import zipped .app…** (`Ctrl+O`) or **Import .app folder…** (`Ctrl+Shift+O`). You can also drop a zip or a folder on the program's icon.
2. The `.ipa` is saved next to what you imported. If one is already there, you are asked before it is replaced.
3. The result shows the app's name, version, bundle ID, minimum iOS and contents.
4. Click **Open output folder** to see the file, or **Send to Sideloadly** to open it there.

Sideloadly is a separate program and is not included. If it is not found, you can choose `sideloadly.exe` yourself, or set the `SIDELOADLY_PATH` environment variable.

## Use the command line

The command line needs Python 3.8 or newer and nothing else. It also runs on macOS and Linux.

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

You need Windows and Python 3.11 or newer. Install [Inno Setup 6](https://jrsoftware.org/isinfo.php) too if you want the installer.

```powershell
python -m pip install pyinstaller
python -m unittest discover tests
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

The results are in `dist`. To run the window straight from the source, use `python ipaconverter_gui.py`.

## Problems

Please [open an issue](https://github.com/lokmenmessabhia/lokpix-ipa-generator/issues) and include the exact error message.

LokPix IPA Generator is not affiliated with Apple or Sideloadly.

## Licence

[MIT](LICENSE). You may use, change and share the code if you keep the copyright notice.
