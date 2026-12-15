# Code signing plan for Cut2Clip (Windows)

Status as of 2026-12-16: **not signed yet.** That is why Windows
SmartScreen says "Unknown publisher" and "Windows protected your
PC" for `Cut2Clip-Setup-*.exe`. The warning does not mean the
file is malware; SmartScreen warns on any unsigned, rarely
downloaded executable. Clicking **More info -> Run anyway**
installs it. Each release also ships a `.sha256` checksum file
so the download can be verified against the build.

Metadata is already in place (version resource in
`packaging/version_info.txt`, manifest in `packaging/app.manifest`,
VersionInfo block + stable AppId in `packaging/installer.iss`),
which signing providers require. Metadata alone does not remove
the SmartScreen warning; only a signature plus download
reputation does, and since 2024 no certificate type (OV, EV,
Azure Artifact Signing) bypasses SmartScreen instantly —
reputation builds over clean downloads.

## Chosen route: SignPath Foundation (free for OSS)

Cut2Clip is MIT-licensed, already released, and actively
maintained, which matches SignPath Foundation's free open-source
program. The certificate is issued to SignPath Foundation, so
Windows shows "SignPath Foundation" as publisher. Every release
needs a manual approval by a named approver.

Before applying, the maintainer must:

1. Enable MFA on the GitHub account (and later on SignPath).
2. Keep the "Code signing policy" section in `README.md`,
   including: "Free code signing provided by SignPath.io,
   certificate by SignPath Foundation" (add that exact line
   only once the project is accepted).
3. Apply at https://signpath.org/ with the repository URL,
   the release/download URL, and a short project description.
   Acceptance is discretionary and includes a reputation check.

After acceptance, wire the release workflow:

- Install the SignPath GitHub App on the repository.
- Build the installer on GitHub-hosted runners (already the
  case), upload it with `actions/upload-artifact`, then submit
  it with `signpath/github-action-submit-signing-request`
  using an API token stored as a repository secret.
- Sign both `cut2clip.exe` (before Inno Setup wraps it) and
  the final `Cut2Clip-Setup-*.exe`.
- An approver approves each signing request in SignPath;
  the signed installer is then attached to the GitHub Release
  together with its `.sha256` file.

Do not add the signing step to the workflow before acceptance:
without a SignPath project/token it would only break releases.

## Alternatives checked (2026-12-16)

| Option | Cost | Notes |
| --- | --- | --- |
| SignPath Foundation | Free | OSS only, shared publisher name, manual approval per release |
| Azure Artifact Signing | $9.99/month | Individuals only in US/Canada; organizations in listed countries — Bangladesh is not eligible |
| Certum Open Source (cloud) | EUR 49/year | Individuals, non-commercial OSS only, SimplySign cloud; confirm Bangladeshi ID/utility bill acceptance before paying |
| SSL.com IV + eSigner | ~$309/year | Individual certificate, CI-friendly cloud HSM |
| EV certificates | EUR 379+/year | Companies only, and EV no longer bypasses SmartScreen |

Sources: https://signpath.org/terms.html,
https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options,
https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation,
https://azure.microsoft.com/en-us/pricing/details/artifact-signing/,
https://shop.certum.eu/open-source-code-signing-on-simplysign.html
