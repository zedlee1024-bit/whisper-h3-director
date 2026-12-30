# Whisper H3 Director · 分镜导演

把故事拆成可拍的镜头，检查前后动作是否衔接，再导出分镜看板、六字段剧本和预排字幕。

这是一个面向 MiniMax H3 创作流程的社区 Codex Skill，与语音识别项目 OpenAI Whisper 无关。也可以单独运行 Python 工具。离线工具只处理文本，不读取视频、上传素材或调用生成服务。

## 先试一遍

使用 macOS 或 Linux、Python 3.9 及以上版本。只依赖 Python 标准库。在仓库根目录运行以下命令。

```sh
python3 -IB scripts/plan.py references/example.json
python3 -IB scripts/plan.py references/example.json --out demo
```

样例《末班车》有两个连续镜头，共 484 帧，按 24 fps 约为 20.17 秒。打开 `demo/board.html` 查看分镜。第二镜会提示未指定参考音色，方便确认哪些内容仍需人工核对。再次导出时请换一个新目录名。

| 文件 | 用途 |
| --- | --- |
| `board.html` | 无 JavaScript、无外部资源的离线看板 |
| `script.json` | 用于兼容画布的剧本数组，每镜包含 title、text、sound、voice、role、line |
| `settings.json` | 保存时长、表演节拍、参考图用途和音轨等完整方案，可修改后重跑 |
| `draft.srt` | 有台词或说明时输出，按帧预排，后续按实际语音校准 |

**导入前注意**　六字段剧本不携带时长、素材绑定或剪辑参数，导入后需对照看板逐镜设置。输出文件含剧本原文，分享前请检查隐私和素材授权。

## 作为 Codex Skill 使用

将本仓库克隆到个人技能目录。已有同名目录时，请先检查旧版，避免覆盖本地修改。

```sh
skills="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$skills"
git clone --branch v1.0.0 --depth 1 https://github.com/zedlee1024-bit/whisper-h3-director.git "$skills/whisper-h3-director"
```

在 Codex 中可以这样提出任务。

> 使用 $whisper-h3-director 把这段故事改成两个连续镜头。保留原台词，给出参考图用途、离线看板和字幕草稿。先不生成视频。

## 设计与使用范围

- [导演手册](references/direction.md) 介绍因果节拍、微表情、对白、走位和跨镜连续性。
- [方案格式](references/plan.md) 定义单镜帧数、动作区间、首尾图、多图参考、音色与字幕。可从[虚构示例](references/example.json)开始编辑。
- [画布交付](references/canvas.md) 说明如何复核参考图、音轨和成片。
- 编排采用固定的 24 fps 档位与横竖两种画幅。参数限制是本工具的兼容约定，具体平台能力请以实际工作台为准。结构校验不能判断表演质量、参考素材是否可用或渲染是否成功。

## 测试与许可

```sh
python3 -IB scripts/test_plan.py
```

创作方法改编自[漫剧老李 v6.9.8](https://github.com/lixiaoxiao9888-create/manju-laoli-skill/releases/tag/v6.9.8)，保留上游版权声明。校验与静态看板工具独立实现。项目采用 [MIT 许可](LICENSE)。
