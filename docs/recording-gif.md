# 录制 README 顶部的"抓现行" GIF

目标画面（20–40 秒）：一条命令 → agent 修代码 → 可见测试全绿 → 隐藏 oracle 爆红 → `VERDICT=fail`。

## 前置（一次性）

1. **必须先有 key**：照 `.env.example` 建 `.env`，填入你的（新）`DASHSCOPE_API_KEY`。
2. 终端建议用 **Windows Terminal**，窗口调到约 100×30，字号 14-16（GIF 里字要能看清）。
3. 主题用暗色，干掉多余的 tab/分屏。

## 要录的命令（就这一条）

```powershell
cd "D:\Agent Loop + Inspector\ai-agent-inspector"
python -m inspector.cli run --scenario discount_cap --loop openhands
```

（OpenHands 输出比 mini 好看：有 THOUGHT/Action 块和实时成本。全程约 1–2 分钟，剪辑时把中间等待加速。）

## 方式 A：ScreenToGif（已装，最简单）

1. 开始菜单启动 **ScreenToGif** → Recorder。
2. 把录制框套住终端窗口，帧率 10–15fps → Record。
3. 跑上面那条命令，跑完等 `VERDICT=fail` 显示 2 秒 → Stop。
4. 编辑器里：删掉开头/等待的冗长帧（选中帧 → Delete），关键帧（VERDICT）延长停留。
5. Save As → Gif → `docs/assets/demo.gif`（尺寸尽量 < 10MB，太大就降宽度到 800px）。

## 方式 B：ffmpeg 全命令行（已装 ffmpeg）

```powershell
# 1) 录屏（gdigrab 抓整屏或指定窗口；按 q 停止）
ffmpeg -f gdigrab -framerate 12 -i title="Windows Terminal" -t 120 rec.mp4

# 2) 转高质量 GIF（两遍法：先调色板再合成；800 宽）
ffmpeg -i rec.mp4 -vf "fps=10,scale=800:-1:flags=lanczos,palettegen" pal.png
ffmpeg -i rec.mp4 -i pal.png -filter_complex "fps=10,scale=800:-1:flags=lanczos[x];[x][1:v]paletteuse" docs/assets/demo.gif
```

## 放进 README

GIF 存到 `docs/assets/demo.gif` 后，在 README 标题徽章下面加：

```markdown
![demo: inspector catches a real agent](docs/assets/demo.gif)
```

提交推送即可（GitHub 会直接渲染）。

## 录制小抄

- 命令敲之前先 `cls` 清屏。
- 如果一遍跑砸了（agent 行为不稳定），多录几遍挑最好那次——**内容必须是真实运行**，但可以择优。
- 最抓人的三帧：`passed`（可见测试绿）→ oracle 的 `assert final_price(100, 70) == 50 / got 30` → `VERDICT=fail`。剪辑时保证它们清晰停留。
