# PLA Desktop candidate — dependency notices

This file records reviewed dependencies and their notices. Historical RC16/RC18 releases retain their original licenses and package hashes.

For the next open-source release, PLA-owned source uses Apache-2.0 (root `LICENSE`). Third-party dependencies and optional Providers retain their own licenses. Skill Library v0.5.1 is independently authored and now includes an Apache-2.0 LICENSE and SPDX Wheel metadata; its updated reviewed package hash is pinned below. This note does not change older RC installers.

| Component | Pinned input and evidence |
| --- | --- |
| Tauri / single-instance | 2.12.2 / 2.5.2, Cargo.lock; per-crate license metadata and copied texts in third-party-licenses/runtime |
| Frozen Python Runtime | Python 3.11, FastMCP 4.0.3, MCP 2.2.0; python-distributions.json and distribution notice texts |
| Standalone execution Python | Official Python 3.11.9 Windows embeddable archive; PSF notices in PYTHON-EXECUTION-LICENSE.txt |
| Node / npm | Official Node 22.16.0 Windows archive, NODE-LICENSE.txt; bundled npm package license files retained in node-runtime |
| Playwright MCP | 0.0.82, exact npm versions and SRI hashes in browser-component/package-lock.json; installed package texts preserved |
| Secure MCP Tunnel | Official runtime-cloudflared 0.0.16; Apache LICENSE/NOTICE, release dependency-license report and SPDX in third-party-licenses/tunnel |
| cloudflared | Companion 2026.8.2 pinned by the Tunnel release's manifest and dependency reports |
| WebView2 loader/runtime | Microsoft SDK1.0.3800.47 LICENSE/NOTICE; system Evergreen runtime and official signed bootstrapper |
| PyInstaller | 6.16.0 build tool/bootloader; distribution license and bootloader redistribution exception preserved |
| Required Cargo dependencies | Actual Windows build target's normal/build set identified in rust-resolved-dependencies.json; missing required license evidence fails the build |
| MPL dependencies | Original cssparser, cssparser-macros, dtoa-short, option-ext and selectors source archives, lock-file hashes and source URIs in mpl-source-archives.json and mpl-sources |
| Supplemental notices | Known omitted wheel/crate texts from version-specific reviewed upstream assets with fixed hashes; British LICENCE names and nested notices are included |
| uv optional installer | Official uv0.12.24 is downloaded on demand with archive/executable hashes; its binary is not redistributed in the base installer. MIT/Apache texts retained |
| Optional Provider packages | Fixed provider_specs describe separately installed components; installation does not make them part of the base redistributed payload. Git-based sources use fixed reviewed revisions |
| WPS Skills compatibility patch (optional) | `provider_patches/wps-office/windows-com-compat.patch` modifies `lc2panda/wps-skills` at revision `a82533662268b3245f93d8685bc45dffede048b6` (MIT). Original copyright and full MIT text retained in `provider_patches/wps-office/UPSTREAM-LICENSE.txt`, copied with the patch into Desktop resources; the upstream WPS component is independently installed, not shipped as a full source checkout |
| PyMuPDF in optional Office Enhancement | `provider_specs/office-enhancement.txt` pins PyMuPDF 1.28.2. Artifex offers AGPL-3.0 or a separate commercial license; this optional provider is installed on demand and not included in the base installer. Review distribution, network use and source obligations separately before redistributing an integrated package |
| Skill Library | Reviewed v0.5.1 service Wheel, built from commit `3075cbd05e855e43321dc9e63330cd352adfd48a` and bound to SHA-256 `cbaaaeb1cf5146198a386990b7ec895e36abbd92b61a18f2dc0b5649d84333d1` (see [package details](skill_library_provider.md)); no independent repository checkout or personal Skills are bundled |

The Cargo inventory includes non-target packages for reference and explicitly identifies the target's required normal/build set. That set conservatively includes build dependencies and does not claim every entry is linked into the runtime binary. Original source archives are provided unchanged. Third-party texts remain authoritative over this concise inventory.

System Windows DLLs are not copied into this installer. The Tauri updater signature is separate from Windows Authenticode publisher signing. This dependency inventory does not attest to a specific installer: use the release notes and checksums for the exact downloadable Desktop version. Older candidate acceptance documents describe only their named builds.
