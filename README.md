# PhotoScore Lyrics

从原谱图识别歌词，挂到 PhotoScore `.opt` 里已有的音符上。桌面校订器和 PaddleOCR 服务分别安装，使用 HTTP 连接。支持简体中文、繁体中文、英文和日文，可以在同一行混排扫描。

- 桌面校订器支持整谱、单页和单条谱表扫描，可核对、补录、换挂、批量应用或删除歌词。
- 重扫时可保留旧结果并补空缺，也可用新结果替换所选范围。
- 工程保存各段歌词和延伸范围。可按节奏跨声部复制，将第一段写入 OPT 副本，并为 MusicXML 的每个和弦音补齐歌词。

## 快速开始

推荐 64 位 Python 3.13。先克隆仓库，再分别部署 OCR 服务和桌面客户端。默认服务地址为 `http://127.0.0.1:8872`。

```sh
git clone https://github.com/ACC1223/photoscore-lyrics.git
cd photoscore-lyrics
```

### OCR 服务 · Windows

在 PowerShell 中运行以下命令。OCR 服务使用独立的虚拟环境，默认使用 CPU。

```powershell
py -3.13 -m venv .venv-ocr
.\.venv-ocr\Scripts\python.exe -m pip install paddlepaddle==3.3.0 --index-url https://www.paddlepaddle.org.cn/packages/stable/cpu/
.\.venv-ocr\Scripts\python.exe -m pip install ".[ocr]"
.\.venv-ocr\Scripts\photoscore-lyrics-ocr.exe
```

保留服务窗口。在另一个窗口检查状态，模型加载完成后会返回 `{"status":"ok","protocol":1}`。

```powershell
Invoke-RestMethod http://127.0.0.1:8872/health
```

### OCR 服务 · Docker Compose

安装 Docker 和 Compose 后，在仓库根目录运行以下命令。镜像使用 Linux x86-64、CPU 版 PaddlePaddle。Compose 在本机回环地址上发布端口，模型保存在命名卷里。

```sh
docker compose up --build -d
docker compose logs ocr
curl http://127.0.0.1:8872/health
```

### 模型与端口

- 第一次启动会从 PaddleX 的 BOS 模型源下载 `PP-OCRv5_mobile_det` 和 `PP-OCRv5_server_rec`。原生服务的默认模型缓存为 `~/.photoscore-lyrics/ocr-models`，可用 `PADDLE_PDX_CACHE_HOME` 指定位置。离线运行时，可将已解压的两个官方模型目录放在同一个父目录，并用 `photoscore-lyrics-ocr --models <父目录>` 启动。[PaddleX 模型下载表](https://paddlepaddle.github.io/PaddleX/3.7/pipeline_usage/tutorials/ocr_pipelines/OCR.html)
- 自行配置了相容的 PaddlePaddle GPU 环境时，可传入 `--device gpu:0`。CPU 安装命令中的框架版本和官方源见 [PaddlePaddle 安装说明](https://paddlepaddle.github.io/PaddleX/3.7/installation/paddlepaddle_install.html)。
- 可用 `--port` 更换服务端口。若服务在另一台机器上，可通过 SSH 把它的 8872 端口转发到本机，或由 HTTPS 反向代理转发。内置 `LYRIC_OCR_TOKEN` 可给识别接口加 Bearer 令牌，服务端与客户端启动时需设置相同的值。GitHub 仓库提供源代码，OCR 由部署并启动的服务接收。

### 桌面客户端

客户端只需要 Tkinter、Pillow 和用于打开 PDF 的 PyMuPDF。使用与 OCR 服务分开的终端和虚拟环境。

```powershell
py -3.13 -m venv .venv-client
.\.venv-client\Scripts\python.exe -m pip install ".[desktop]"
.\.venv-client\Scripts\photoscore-lyrics.exe
```

Linux 桌面版使用 `python3 -m venv .venv-client`，再通过 `.venv-client/bin/python -m pip install ".[desktop]"` 安装。若 Tkinter 缺失，请安装发行版的 Tkinter 软件包。入口为 `.venv-client/bin/photoscore-lyrics`。

可用工具栏的「OCR 服务」修改本次地址，也可以启动时传入 `--ocr-url` 或设置环境变量 `LYRIC_OCR_URL`。设置了令牌时，客户端会将令牌用于其启动时指定的服务地址。

## 校订与导出

1. 在 PhotoScore 里正常另存为 V5 `Manscrpt` 类型的 OPT 文件。打开校订器并选择该文件。
2. Windows 上会尝试读取当前用户的 PhotoScore 扫描缓存。也可点「选择原谱」提供同页序的 PDF，单页谱可以提供图片。扫描时只把谱表下方的裁图发给配置的 OCR 服务，页面匹配、校订工程和 OPT 读写都在客户端完成。
3. 选择扫描范围和语言。中文歌里有 `La`、`oh` 时同时勾选中文和英文。重扫可选「保留并补充」或「用新扫描结果替换」。
4. 「待核对」表示已经挂到音符，文字的识别置信度偏低。「待挂接」表示需要确认目标音符。点任一和弦符头可给整组和弦挂字。按住 Shift 可连选歌词，批量应用或删除。
5. 「保存工程」保存为 `.lyrics.json`。工程引用原 OPT，移动工程时请一并保留原 OPT。点「另存 OPT」把第一段已确认的歌词写入新文件，再回 PhotoScore 打开副本。

跨声部复制需要同一首谱由 PhotoScore 导出的 MusicXML，用于确认拍位和时值。「导出歌词」可以把第一段和弦歌词补齐到 MusicXML 各音，也可以输出 Sibelius 定时歌词。随附的 Sibelius 插件仍需根据所用版本验收，文件可用 `photoscore-lyrics --write-sibelius-plugin ImportPhotoScoreLyrics.plg` 生成。

## HTTP 接口

- `GET /health` 返回服务状态和协议版本。
- `POST /v1/ocr` 接收 `Content-Type: image/png` 和 PNG 文件原始字节。单图上限为 12 MiB、2400 万像素。
- 返回 `{"protocol":1,"words":[{"text":"La","bounds":[12,8,40,22],"confidence":0.98,"line":0}]}`。四个坐标是裁图内的左、上、右、下边界。

```sh
curl --fail-with-body -H 'Content-Type: image/png' \
  --data-binary '@staff-lyrics.png' http://127.0.0.1:8872/v1/ocr
```

## 测试与许可

在安装项目依赖的环境中运行 `python -m unittest discover -s tests -t .`。OCR 服务的 HTTP 测试还需要 FastAPI 和 Uvicorn，可以单独安装这两个依赖。

项目源码采用 [MIT 许可证](LICENSE)。PhotoScore 和 Sibelius 需分别从各自发行方获得。OCR 服务借鉴了 [Audiveris-Bandscore](https://github.com/hibikiwtnb/audiveris-bandscore#3-建置與使用) 的端口部署方式，使用独立的接口协议。
