# Releasing

1. Set the new version in `pyproject.toml`, `src/prontus/__init__.py` and
   `integrations/claude-plugin/.claude-plugin/plugin.json`.
2. Add a `## <version>` section to `CHANGELOG.md`. It becomes the release notes.
3. Merge to `main`, then either tag that commit (`git tag v<version> && git push origin v<version>`), or on GitHub draft
   a new release, create the tag `v<version>` on `main` there and publish it. The workflow fills in the files and notes.

The tag starts `.github/workflows/release.yml`. It runs the tests, builds the Mac download and the wheel, installs both on
a real Mac, builds the Windows installer, and only then creates the GitHub release with checksums and a build attestation
(`gh attestation verify <file> -R tanmayarya29/prontus`).

A pull request that touches these files, or a manual run, does everything except publish.

A version change does not rebuild the Mac app, so people who update keep the permissions they gave it.

After the first release that carries `Prontus-Setup.exe`, set `INSTALLER = True` in `site/build.py` and put the download link back under "Windows and Linux" in `README.md` and `docs/GUIDE.md`.
