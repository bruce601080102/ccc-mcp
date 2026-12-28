# 星野鐵道 · Hoshino Rail

[繁體中文首頁](../../../README_ZH.md) · [English home](../../../README.md) · [原始需求 / Brief](brief.txt) · [六份作品 / Download](rail.zip)

解壓縮後打開 `index.html`。在上方切換模型與執行方式，或直接打開各自的 HTML。這是離線訂票示範。

Unzip and open `index.html` to switch models and workflows. Each original HTML file also works on its own. This is an offline booking demo.

## Opus 5.5 · medium

| 原生<br>Claude Code | MemoWagon<br>專案對話 · Chat | MemoWagon<br>Goal |
|:--:|:--:|:--:|
| [![Opus 5.5 · native · Moonlight](opus-native.webp)](opus-native.webp) | [![Opus 5.5 · ccc · Moonlight](opus-ccc.webp)](opus-ccc.webp) | [![Opus 5.5 · goal · Moonlight](opus-goal.webp)](opus-goal.webp) |
| [![Opus 5.5 · native · Sunset](opus-native-sunset.webp)](opus-native-sunset.webp) | [![Opus 5.5 · ccc · Sunset](opus-ccc-sunset.webp)](opus-ccc-sunset.webp) | [![Opus 5.5 · goal · Sunset](opus-goal-sunset.webp)](opus-goal-sunset.webp) |
| [![Opus 5.5 · native · Mobile](opus-native-mobile.webp)](opus-native-mobile.webp) | [![Opus 5.5 · ccc · Mobile](opus-ccc-mobile.webp)](opus-ccc-mobile.webp) | [![Opus 5.5 · goal · Mobile](opus-goal-mobile.webp)](opus-goal-mobile.webp) |
| [![Opus 5.5 · native · Ticket](opus-native-pass.webp)](opus-native-pass.webp) | [![Opus 5.5 · ccc · Ticket](opus-ccc-pass.webp)](opus-ccc-pass.webp) | [![Opus 5.5 · goal · Ticket](opus-goal-pass.webp)](opus-goal-pass.webp) |

## Haiku 5.5 · medium

| 原生<br>Claude Code | MemoWagon<br>專案對話 · Chat | MemoWagon<br>Goal |
|:--:|:--:|:--:|
| [![Haiku 5.5 · native · Moonlight](haiku-native.webp)](haiku-native.webp) | [![Haiku 5.5 · ccc · Moonlight](haiku-ccc.webp)](haiku-ccc.webp) | [![Haiku 5.5 · goal · Moonlight](haiku-goal.webp)](haiku-goal.webp) |
| [![Haiku 5.5 · native · Sunset](haiku-native-sunset.webp)](haiku-native-sunset.webp) | [![Haiku 5.5 · ccc · Sunset](haiku-ccc-sunset.webp)](haiku-ccc-sunset.webp) | [![Haiku 5.5 · goal · Sunset](haiku-goal-sunset.webp)](haiku-goal-sunset.webp) |
| [![Haiku 5.5 · native · Mobile](haiku-native-mobile.webp)](haiku-native-mobile.webp) | [![Haiku 5.5 · ccc · Mobile](haiku-ccc-mobile.webp)](haiku-ccc-mobile.webp) | [![Haiku 5.5 · goal · Mobile](haiku-goal-mobile.webp)](haiku-goal-mobile.webp) |
| [![Haiku 5.5 · native · Ticket](haiku-native-pass.webp)](haiku-native-pass.webp) | [![Haiku 5.5 · ccc · Ticket](haiku-ccc-pass.webp)](haiku-ccc-pass.webp) | [![Haiku 5.5 · goal · Ticket](haiku-goal-pass.webp)](haiku-goal-pass.webp) |

## 怎麼測的 · Method

六個獨立專案從相同的空白起點開始。各送出一次[原始需求](brief.txt)，都使用 Claude Code 2.1.352，思考等級選 medium，沒有另外指定 Skill。三種方式使用相同的票價與功能要求。

- **原生 Claude Code** 直接在空白資料夾交付。
- **MemoWagon 專案對話** 由控制台帶入專案說明與設計指引。
- **MemoWagon Goal** 自動規劃，核准後按階段實作和審查。表頭的模型用於規劃與製作。Haiku 組另跑了內建體驗檢查。Opus 組在實作和審查後，將海報風格與手機操作留給使用者確認。

[作品包](rail.zip)保留各組原始 HTML，另附一個切換作品的入口。以下操作在 Chrome 以 **1280 × 860** 和 **375 × 812** 離線實測。截圖保留完整頁面，長度隨內容變化。六份作品在兩種寬度都走完了以下步驟。

1. 打開月夜 21:40，核對一人 680 元。
2. 切到夕照 17:20，核對一人 520 元。
3. 增加至二、三、四人，核對 1,040、1,560、2,080 元。
4. 領票後核對時間與總額，再按「返回重選」。

Each run started in an empty project with the same Traditional Chinese brief, Claude Code 2.1.352, and medium effort. One request per run, with no extra Skill specified. Direct runs used Claude Code. Project chat added memowagon project context and design guidance. Goal runs added planning, approval, implementation, and review. The listed models are for planning and production. The Haiku Goal also ran the built-in first-use check. The Opus Goal asked for a human review of the poster design and mobile experience.

The ZIP contains the original HTML files and a separate switcher. We tested all six sites in Chrome at **1280 × 860** and **375 × 812**. Screenshots show the entire page, including content below the fold. Starting with the 21:40 service at NT$680, we switched to 17:20 at NT$520, checked totals of NT$1,040, NT$1,560 and NT$2,080 for two to four people, collected a ticket, checked the time and total, and returned to booking.
