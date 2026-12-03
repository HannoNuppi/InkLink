(() => {
  const repository = "HannoNuppi/InkLink";
  const releaseList = `https://api.github.com/repos/${repository}/releases?per_page=15`;
  const fallback = `https://github.com/${repository}/releases`;
  const assetName = "InkLink-windows-x64.zip";
  const mainButton = document.getElementById("download-button");
  const heroButton = document.getElementById("hero-download");
  const mainLabel = document.getElementById("download-label");
  const heroLabel = document.getElementById("hero-download-label");
  const note = document.getElementById("release-note");

  async function loadRelease() {
    try {
      const response = await fetch(releaseList, {
        headers: { Accept: "application/vnd.github+json" },
        cache: "no-store"
      });
      if (!response.ok) throw new Error("Release list unavailable");
      const releases = await response.json();
      const release = releases.find(item =>
        !item.draft && Array.isArray(item.assets) &&
        item.assets.some(asset => asset.name === assetName)
      );
      if (!release) {
        note.textContent = "Der erste Windows-Build wird über GitHub Actions veröffentlicht.";
        mainButton.href = fallback;
        heroButton.href = fallback;
        return;
      }
      const asset = release.assets.find(item => item.name === assetName);
      mainButton.href = asset.browser_download_url;
      heroButton.href = asset.browser_download_url;
      mainLabel.textContent = `Windows herunterladen · ${release.tag_name}`;
      heroLabel.textContent = `Download für Windows · ${release.tag_name}`;
      const date = new Date(release.published_at || release.created_at);
      note.textContent = `Build vom ${date.toLocaleDateString("de-DE")} · ${Math.max(1, Math.round(asset.size / 1024 / 1024))} MB`;
    } catch (_error) {
      note.textContent = "Release-Seite öffnen, um verfügbare Builds zu sehen.";
      mainButton.href = fallback;
      heroButton.href = fallback;
    }
  }

  loadRelease();
})();
