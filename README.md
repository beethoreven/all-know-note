# 全知筆記

個人用的 Android 筆記 App，筆記存在使用者自己的 Google 雲端硬碟，手機上只留文字和最近看過的圖片與影片。

這個 repo 把各部分集合在一起，本身不部署：

| 資料夾 | 內容 |
|---|---|
| [all-know-note-app](https://github.com/beethoreven/all-know-note-app) | Android App（Flutter） |
| [all-know-note-web](https://github.com/all-know-note/all-know-note-web) | 網站與管理後台（GitHub Pages） |
| [router-backend](https://github.com/beethoreven/router-backend) | 共用後端，全知筆記的 API 在 `/all-know-note` |
| `docs/SPEC.md` | 規格：功能、資料格式、同步與清理的規則 |
| `tools/evernote` | 把 Evernote 的匯出檔（ENEX）轉成 App 可以匯入的檔案 |
| `tools/sync_texts.sh` | 把 App 的使用者條款與隱私權政策複製到網站 |

## 取得原始碼

```bash
git clone --recurse-submodules https://github.com/beethoreven/all-know-note.git
```

建置、測試與打包的方法寫在各部分自己的 README。

## 從 Evernote 搬移

需要 Python 3.15、ffmpeg，以及登入過的 Evernote 電腦版（記事本名稱與星號只存在它的資料庫裡，工具只讀取副本）。

```bash
cd tools/evernote && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

在 Evernote 電腦版把每一本記事本匯出成 ENEX 放進同一個資料夾，再執行：

```bash
.venv/bin/python convert.py <ENEX 資料夾> <輸出資料夾> --download
```

每本記事本會變成一個 `.zip`，在 App 的「匯入/匯出」匯入。`report.txt` 列出轉換結果與需要看一下的地方；遇到沒有處理規則的格式時不會輸出任何檔案。輸出的檔案沒有加密，匯入後請刪除。

測試：

```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest
```
