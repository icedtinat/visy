# Third-Party Notices

## Kubai Icons

Visy includes duotone SVG interface icons from [Kubai Icons](https://github.com/kubai087/kubai-icons) by Kubai087. They are included as part of the Visy interface. Do not redistribute them as an icon set, pack or library. The [original Kubai Icons License](licenses/KUBAI-LICENSE.txt) is included in full.

## Visual References

Visy's particle effect was written for this application. Its visual references include [Inspora](https://www.inspora.design/posts/1-50) and [Circuit Flash](https://pro.reactbits.dev/docs/components/circuit-flash). No reference-site images or videos are bundled.

## Software Dependencies

The source dashboard uses [Playwright and keyring](requirements.txt). The Mac app also bundles Python, the Playwright driver and Node runtime, PyObjC, and their supporting libraries. Build dependencies are listed in [macos/requirements-build.txt](macos/requirements-build.txt). License texts for bundled components are under `Contents/Resources/licenses/runtime` in Visy.app. Google Chrome is installed separately. Each third-party component retains its own license.

The Windows build includes Python, Playwright and its Node driver, keyring with pywin32-ctypes, tzdata and their supporting libraries. See [the Windows build requirements](windows/requirements-build.txt) for package versions. The extracted Visy folder contains the runtime notices under `licenses/runtime`, with Node and Playwright notices in `_internal/playwright/driver`. Google Chrome is installed separately.
