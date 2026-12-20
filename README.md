# Viso

本地运行的美签预约助手，正在将现有加拿大 / Toronto 后端升级为清晰的双语界面。

## 当前保存的版本

- **新版交互预览**：预约偏好为主、紧凑黑色粒子倒计时卡片、领馆多选、日历、观测图表、明暗主题与中英文。
- **原有后端与旧界面源码**：保留供后续接入，当前仍以 Toronto / B2 为中心。
- 新版界面使用示例数据，**尚未接入真实监控或预约**；多选领馆不代表后端已支持多领馆。
- 不包含账号、密码、真实申请编号、浏览器会话或历史记录。

## 在另一台电脑预览

需要 Git 和 Python 3，不需要安装 Python 依赖或设计技能。

```sh
git clone https://github.com/icedtinat/viso.git
cd viso
python3 -m http.server 4173 --bind 127.0.0.1 --directory .design-flow/local-visa
```

浏览器打开：<http://127.0.0.1:4173/prototype.html?screen=D01>

从引导页开始：<http://127.0.0.1:4173/prototype.html?screen=H00>

所有控件操作只修改当前页面的演示状态；刷新会重置。不要在预览输入真实密码。Ctrl+C 停止预览服务器。

## 继续开发

先阅读 [接续说明](docs/HANDOFF.md)。主要修改文件：

- `.design-flow/local-visa/prototype.html`：新版界面，内联 CSS、JS 和 SVG。
- `.design-flow/local-visa/flow.yaml`：页面与交互流程。
- `docs/copy-viso.md`：文案、双语和图标规范。
- `app.py`、`engine.py`、`helper.py`、`core.py`、`observations.py`：旧版服务与预约流程。
- `web/`：旧版界面；启动后端显示的是它，并非新版预览。
- `tests/`：原有功能与模拟站点测试。

后端仅支持 macOS Keychain。示例配置的账号和申请编号为空，自动预约默认关闭。开发接入前自行填入本机配置；不能把 UI 里的示例数据用作真实预约数据。旧版设置流程尚未面向新用户完整整理，不应作为即装即用的发行版。

安装后端开发依赖（不启动监控）：

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
python -m unittest discover -s tests -v
```

## 许可

这是私有开发快照，尚未选定整个项目的开源许可证。Kubai 图标的单独条款见 [第三方说明](THIRD_PARTY_NOTICES.md)。准备公开发布时，应先完成 `docs/open-source-release-plan.md`。
