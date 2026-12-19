# boxd mark

The original `icon.png` is bundled byte for byte from the official boxd Dify integration:

- Source: https://raw.githubusercontent.com/boxd-sh/boxd-dify/9424e1b0fd1fe0ef8e41ae025330df7369b9e9e2/_assets/icon.png
- Revision: `9424e1b0fd1fe0ef8e41ae025330df7369b9e9e2`
- SHA-256: `63be76d860aaf268f784d2c27c8f4cac474e845fd3d6879a0472608b94ed5a5c`
- License: MIT, copyright (c) 2026 Azin; the complete notice is in `LICENSE`.

`../../boxd.svg` embeds these same bytes. Its luminance mask removes the original
opaque dark background rather than treating that background as part of the mark.
The shared `CustomMark` then paints the silhouette in `currentColor` in either theme.
The path geometry is not redrawn.
