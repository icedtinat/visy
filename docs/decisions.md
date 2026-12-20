## 2026-12-20 · 加拿大作为首发适配范围
- Decided by: Codex default，基于用户允许先做加拿大的范围。
- Why: 已有真实运行证据只覆盖加拿大多伦多；其他城市必须完成地址、时区、日期和成功回执校验。
- Rejected: 用通用国家选择器承诺任意站点可用，现有代码无法支撑。
- Rests on: 当前 core.py、engine.py 的 Toronto 与 en-ca 固定路径，以及本聊天需求。

## 2026-12-20 · 先确认完整流程再接入正式程序
- Decided by: design-flow 技能要求。
- Why: 账号连接、自动预约授权和已有预约保护的行为需要在连接真实账户前可审阅。
- Rejected: 直接替换已成功预约的生产界面，避免意外启动任务。
- Rests on: design-flow/SKILL.md (local skill)。

## Viso refinement
User requested a simpler shared brand, richer monochrome surfaces, direct overview editing, multiple consulates and custom controls. Prototype now uses Viso, route arcs and a dot texture, a 50/50 monitoring/preferences layout, multi-select location chips, month calendars and styled interval menus. Applies only to the interactive preview; production configuration is untouched.

## Preference-first overview
The user requested a compact animated check card inside the preference editor, a digital particle style based on the linked Inspora reference, unified Kubai icons, and plain localized copy. The preview now uses a black dotted-wave card with pause/reduced-motion support. The main title names U.S. visa appointments. Runtime errors retain action/recovery information while ornamental subtitles are removed.
