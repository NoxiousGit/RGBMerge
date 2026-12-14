# Release maintenance

NoxxRGB uses GPL-3.0-only. Retain LICENSE and the third-party notices. Use the maintainer’s public identity and GitHub noreply address.

## Windows distributions

Keep the source ZIP, matching openrgb-python and pystray archives, build instructions, inventory and SHA-256 manifest beside any portable release. See [BUILD.md](BUILD.md) for recombination. The portable relies on the external Microsoft VC++ v14 x64 runtime. Verify native advisories, clean Windows startup and tray actions before publishing binaries.

## Sponsorship

After the maintainer selects and verifies a funding platform, add its confirmed account to .github/FUNDING.yml and enable the sponsor button in repository settings.
