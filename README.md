# 全知筆記

個人用的 Android 筆記 App，筆記存在使用者自己的 Google 雲端硬碟，手機上只留文字和最近看過的圖片與影片。

這個 repo 把各部分集合在一起，本身不部署：

| 資料夾 | 內容 |
|---|---|
| [all-know-note-app](https://github.com/beethoreven/all-know-note-app) | Android App（Flutter） |
| [all-know-note-web](https://github.com/all-know-note/all-know-note-web) | 網站與管理後台（GitHub Pages） |
| [router-backend](https://github.com/beethoreven/router-backend) | 共用後端，全知筆記的 API 在 `/all-know-note` |
| `docs/SPEC.md` | 規格：功能、資料格式、同步與清理的規則 |
| `tools` | 跨部分使用的工具 |

## 取得原始碼

```bash
git clone --recurse-submodules https://github.com/beethoreven/all-know-note.git
```

建置、測試與打包的方法寫在各部分自己的 README。
