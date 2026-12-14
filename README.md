# all-know-note

## 中文

全知筆記（all-know-note）是個人用的 Android 筆記 App：筆記可以放圖片、GIF 與影片，存在使用者自己的 Google 雲端硬碟，手機上只留文字和最近看過的檔案。這個 repo 本身不部署，用 git submodule 把三個子系統掛在一起，另外放規格與搬移工具。各子系統的設計與建置步驟，請看它們自己的 README。

### 子系統

| 子系統 | Repo | 部署/產出 |
|---|---|---|
| `all-know-note-app/` | [beethoreven/all-know-note-app](https://github.com/beethoreven/all-know-note-app) | Android APK，放在這個 repo 的 GitHub Release |
| `all-know-note-web/` | [all-know-note/all-know-note-web](https://github.com/all-know-note/all-know-note-web) | 網站與管理後台，GitHub Pages |
| `router-backend/` | [beethoreven/router-backend](https://github.com/beethoreven/router-backend) | 好幾個 App 共用的後端（Render），全知筆記的 API 在 `/all-know-note` |

### 規格與工具

| 檔案 | 用途 |
|---|---|
| `docs/SPEC.md` | 規格：功能、資料格式、同步與清理的規則 |
| `tools/evernote/` | 把 Evernote 的筆記轉成 App 可以匯入的檔案 |
| `tools/sync_texts.sh` | 把 App 內建的使用者條款與隱私權政策複製到網站，讓兩邊永遠是同一份 |

### 使用方式

**第一次拿到全部程式碼：**
```bash
git clone --recurse-submodules https://github.com/beethoreven/all-know-note.git
```

**已經 clone 過，只是要把子模組抓齊：**
```bash
git submodule update --init --recursive
```

**更新某個子模組到它自己 repo 的最新版本：**
```bash
cd all-know-note-web
git pull origin main
cd ..
git add all-know-note-web
git commit -m "Update all-know-note-web submodule pointer"
```

最後的 `git add` 與 `git commit` 不能省略：這個 repo 記的是每個子模組停在哪一個 commit，沒有更新這個指標，別人 clone 下來拿到的還是舊版本。

### 上線 SOP

App、網站、後端與 Google 登入要互相填對方的設定才能運作，所以步驟寫在這裡：

1. **Google Cloud**：建立專案並啟用 Google Drive API。設定 OAuth 同意畫面，權限選 `openid`、`userinfo.email`、`userinfo.profile`、`drive.appdata`、`drive.file`。建立一個「網頁應用程式」用戶端，「已授權的 JavaScript 來源」填網站的來源（`https://all-know-note.github.io`，只有網域）；App 與網站都用它的用戶端 ID。再為每一把簽章金鑰各建一個「Android」用戶端，填套件名稱 `tw.com.tutorarthur.allknownote` 與金鑰的 SHA-1。
2. **資料庫**：建一個 PostgreSQL 資料庫，選跟後端同一區。資料表在後端第一次連線時自動建立。
3. **後端**：照 `router-backend` 的 README 部署，加上 `ALL_KNOW_NOTE__` 開頭的環境變數：

   | 變數 | 必填 | 說明 |
   |---|---|---|
   | `ALL_KNOW_NOTE__DATABASE_URL` | 是 | 第 2 步的連線字串 |
   | `ALL_KNOW_NOTE__GOOGLE_CLIENT_ID` | 是 | 第 1 步的網頁用戶端 ID |
   | `ALL_KNOW_NOTE__SESSION_SECRET` | 是 | 一串夠長的隨機字串，不能跟其他 App 相同 |
   | `ALL_KNOW_NOTE__ALLOWED_ORIGINS` | 是 | 網站的來源，跟第 1 步一樣 |
   | `ALL_KNOW_NOTE__FIRST_ADMIN_EMAIL` | 是 | 第一位管理員的 Google 帳號 |
   | `ALL_KNOW_NOTE__APP_REPO` | 否 | 放 App 安裝檔 Release 的 repo。設了之後 App 才會提示有新版本 |
   | `ALL_KNOW_NOTE__FONTS_REPO`、`ALL_KNOW_NOTE__GITHUB_TOKEN` | 否 | 要從後台上傳字體時才需要 |

   部署後 `curl https://<後端網址>/all-know-note/ready` 要回 `"ok": true`。
4. **網站**：在 `all-know-note-web/js/config.js` 填後端網址與用戶端 ID，照網站 README 部署到 GitHub Pages。
5. **App**：後端網址與用戶端 ID 寫在 `all-know-note-app/lib/core/env.dart`，照 App 的 README 打包。

### 從 Evernote 搬移

需要 Python 3.15、ffmpeg，以及在這台 Mac 上登入過的 Evernote 電腦版。工具只讀取它存在本機的資料，不會更動。

1. 準備工具：
   ```bash
   cd tools/evernote && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   ```
2. 打開 Evernote 電腦版，等它把筆記與附件都下載完。
3. 轉換。`--download` 會試著抓回只存了網址的圖片：
   ```bash
   .venv/bin/python convert.py --local <輸出資料夾> --download
   ```
   也可以改用匯出檔：在 Evernote 把每一本記事本匯出成 ENEX，放進同一個資料夾，把 `--local` 換成那個資料夾。
4. 看輸出資料夾的 `report.txt`。有檔案還沒下載，或遇到沒有處理規則的格式時，不會輸出任何檔案，報告會寫是什麼。
5. 每本記事本是一個 `.zip`，在 App 的「匯入/匯出」匯入。這些檔案沒有加密，匯入後請刪除。

工具的測試：

```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest
```

---

## English

all-know-note (全知筆記) is a personal note-taking app for Android. Notes hold pictures, GIFs and videos and live in the user's own Google Drive; the phone keeps only the text and the files looked at recently. This repo is not deployed itself: it ties three subsystems together with git submodules and holds the spec and the migration tool. Each subsystem's design and build steps are in its own README.

### Subsystems

| Subsystem | Repo | Deployed as |
|---|---|---|
| `all-know-note-app/` | [beethoreven/all-know-note-app](https://github.com/beethoreven/all-know-note-app) | Android APK, on that repo's GitHub Releases |
| `all-know-note-web/` | [all-know-note/all-know-note-web](https://github.com/all-know-note/all-know-note-web) | Website and admin console, GitHub Pages |
| `router-backend/` | [beethoreven/router-backend](https://github.com/beethoreven/router-backend) | Backend shared by several apps (Render); the all-know-note API is under `/all-know-note` |

### Spec and tools

| File | Purpose |
|---|---|
| `docs/SPEC.md` | The spec (in Chinese): features, data formats, the rules for syncing and clearing up |
| `tools/evernote/` | Turns Evernote notes into files the app imports |
| `tools/sync_texts.sh` | Copies the app's Terms of Use and Privacy Policy to the website, so both always carry the same text |

### Usage

**Getting all the code the first time:**
```bash
git clone --recurse-submodules https://github.com/beethoreven/all-know-note.git
```

**Already cloned, just fetching the submodules:**
```bash
git submodule update --init --recursive
```

**Moving a submodule to the latest version of its own repo:**
```bash
cd all-know-note-web
git pull origin main
cd ..
git add all-know-note-web
git commit -m "Update all-know-note-web submodule pointer"
```

The final `git add` and `git commit` can't be skipped: this repo records which commit each submodule is at, and without updating that pointer anyone who clones it still gets the old version.

### Setup Guide

The app, website, backend and Google sign-in each need the others' settings, so the steps are here:

1. **Google Cloud**: create a project and enable the Google Drive API. Set up the OAuth consent screen with the scopes `openid`, `userinfo.email`, `userinfo.profile`, `drive.appdata` and `drive.file`. Create a "Web application" client with the website's origin (`https://all-know-note.github.io`, domain only) as authorized JavaScript origin; the app and the website both use its client ID. For every signing key also create an "Android" client with the package name `tw.com.tutorarthur.allknownote` and the key's SHA-1.
2. **Database**: create a PostgreSQL database in the same region as the backend. Tables are created when the backend first connects.
3. **Backend**: deploy as described in the `router-backend` README and add the environment variables prefixed `ALL_KNOW_NOTE__`:

   | Variable | Required | Description |
   |---|---|---|
   | `ALL_KNOW_NOTE__DATABASE_URL` | yes | The connection string from step 2 |
   | `ALL_KNOW_NOTE__GOOGLE_CLIENT_ID` | yes | The web client ID from step 1 |
   | `ALL_KNOW_NOTE__SESSION_SECRET` | yes | A long random string, not shared with any other app |
   | `ALL_KNOW_NOTE__ALLOWED_ORIGINS` | yes | The website's origin, as in step 1 |
   | `ALL_KNOW_NOTE__FIRST_ADMIN_EMAIL` | yes | The first administrator's Google account |
   | `ALL_KNOW_NOTE__APP_REPO` | no | The repo whose Releases hold the app. Without it the app never mentions a new version |
   | `ALL_KNOW_NOTE__FONTS_REPO`, `ALL_KNOW_NOTE__GITHUB_TOKEN` | no | Only for uploading fonts from the admin console |

   Once deployed, `curl https://<backend>/all-know-note/ready` must answer `"ok": true`.
4. **Website**: enter the backend's address and the client ID in `all-know-note-web/js/config.js` and deploy to GitHub Pages as described in its README.
5. **App**: the backend's address and the client ID are in `all-know-note-app/lib/core/env.dart`; build it as described in the app's README.

### Moving from Evernote

Needs Python 3.15, ffmpeg and the Evernote desktop app, signed in on this Mac. The tool only reads what the app keeps there and changes nothing.

1. Prepare the tool:
   ```bash
   cd tools/evernote && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   ```
2. Open the Evernote desktop app and let it download all notes and attachments.
3. Convert. `--download` tries to fetch pictures that are only an address:
   ```bash
   .venv/bin/python convert.py --local <output folder> --download
   ```
   Exports work too: export every notebook as ENEX into one folder and give that folder in place of `--local`.
4. Read `report.txt` in the output folder. When a file isn't downloaded yet, or a note uses a format the tool has no rule for, nothing is written and the report names it.
5. Every notebook is one `.zip`; import it in the app under 「匯入/匯出」. The files aren't encrypted, so delete them afterwards.

The tool's tests:

```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest
```
