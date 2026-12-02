# Changelog

## 0.2.0 — L1i Windows Setup.exe

- Inno Setup installer (`packaging/rag5060.iss`) with root layout under user-chosen folder.
- GitHub Actions `rag-windows-installer.yml`: build Setup.exe + SHA256SUMS; release on `v*` tags.
- Inbox watcher, bind-mount data overlays, external DB/Qdrant profiles (from L1h).
- Catalog/LLM labels: human-readable Russian titles/authors instead of filename translit.
- SmartScreen: unsigned build — use «Подробнее → Выполнить в любом случае».

## 0.1.0 — L1h / L1g baseline

- Quality gate L1g (citations, support, catalog).
- PowerShell install-root / move-data / uninstall.
