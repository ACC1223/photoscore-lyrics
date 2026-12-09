# PhotoScore Lyrics

[English README](README.en.md) · [English user guide](USAGE.en.md)

从原谱图识别歌词，挂到 PhotoScore `.opt` 里已有的音符上。桌面校订器和 PaddleOCR 服务分别安装，使用 HTTP 连接。支持简体中文、繁体中文、英文和日文，可以在同一行混排扫描。

见 [工作原理](ARCHITECTURE.md)，了解服务如何识别裁图、歌词如何挂到音符以及 OPT 如何写回。

- 桌面校订器支持整谱、单页和单条谱表扫描，可核对、补录、换挂、批量应用或删除歌词。
- 重扫时可保留旧结果并补空缺，也可用新结果替换所选范围。
- 工程保存各段歌词和延伸范围。可按节奏跨声部复制，并将第一段写入 OPT 副本。

## 快速开始

### 让 AI 一键部署

把下面的提示词复制给有本机终端权限的 AI 助手。

```text
你是一名部署工程师。请根据 https://github.com/ACC1223/photoscore-lyrics 的 README，在本机部署 photoscore-lyrics 的桌面校订器和 PaddleOCR HTTP 服务。请直接执行部署并完成验收。

1. 先探测操作系统、架构、Python、Docker、显卡及驱动，检查已有安装和 8872 端口占用。
2. 优先复用健康且接口兼容的歌词 OCR 服务。需要新装时，有适配当前系统和硬件的加速后端就用它，否则使用 CPU。将依赖安装到独立环境，按 README 启动服务。若 8872 已被其他程序占用，改用空闲端口并设置客户端的 LYRIC_OCR_URL。
3. 部署桌面端。Windows x64 优先下载并完整解压 GitHub Releases 的发布包，其他平台按 README 从源码运行。
4. 调用 /health，再用一张含文字的测试 PNG 验证实际识别。若可使用桌面界面，启动客户端并确认能打开。保持 OCR 服务运行，报告所选路线、安装位置、服务地址、下次启动方式和实际验证结果。
```

### 1. 环境要求

- 桌面软件使用 Windows x64 发布包，解压即可运行。准备一份由 PhotoScore 正常另存的 V5 OPT，以及对应的原谱 PDF、单页图片或本机 PhotoScore 扫描缓存。
- OCR 服务可部署在本机，也可部署在另一台机器上。Windows 快速安装使用 64 位 Python 3.13，提供 CPU 和 NVIDIA CUDA 路线。其他 GPU 和加速器按对应的 PaddlePaddle 后端部署。Docker Compose 使用 CPU。第一次启动需要联网下载模型。
- 本机服务默认使用 `http://127.0.0.1:8872`。

### 2. OCR 部署

先获取源码，在仓库目录中操作。也可以从 GitHub 下载并解压源码 ZIP。 [项目源码](https://github.com/ACC1223/photoscore-lyrics)

```sh
git clone https://github.com/ACC1223/photoscore-lyrics.git
cd photoscore-lyrics
```

#### Windows CPU

在 PowerShell 中新建 OCR 虚拟环境，并安装 CPU 版 PaddlePaddle 和本项目的 OCR 服务。

```powershell
py -3.13 -m venv .venv-ocr
.\.venv-ocr\Scripts\python.exe -m pip install paddlepaddle==3.3.0 --index-url https://www.paddlepaddle.org.cn/packages/stable/cpu/
.\.venv-ocr\Scripts\python.exe -m pip install ".[ocr]"
```

#### Windows NVIDIA GPU

运行 `nvidia-smi`，确认能列出 NVIDIA 显卡，并且表头的 `CUDA Version` 至少为 13.0。若驱动未达到要求，更新 NVIDIA 驱动或使用 CPU 路线。以下命令使用 PaddlePaddle 3.4.0 的 CUDA 13 官方包，其 CUDA 运行库由 pip 安装。 [Windows CUDA 13 安装包](https://www.paddlepaddle.org.cn/packages/stable/cu130/paddlepaddle-gpu/) · [NVIDIA 驱动兼容说明](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html)

在仓库目录的 PowerShell 中执行以下命令。CPU 和 GPU 的 PaddlePaddle 包各用一个虚拟环境。

```powershell
py -3.13 -m venv .venv-ocr-gpu
.\.venv-ocr-gpu\Scripts\python.exe -m pip install paddlepaddle-gpu==3.4.0 --index-url https://www.paddlepaddle.org.cn/packages/stable/cu130/ --extra-index-url https://pypi.org/simple
.\.venv-ocr-gpu\Scripts\python.exe -m pip install ".[ocr]"
```

#### 其他 GPU 与加速器

OCR 服务可以使用 PaddleOCR 支持的其他硬件后端。PaddleX 为昇腾 NPU、昆仑芯 XPU、寒武纪 MLU、海光 DCU 和燧原 GCU 提供各自的安装指南。使用 AMD 或 Intel GPU 时，也要先确认当前系统和显卡型号有合适的 PaddlePaddle 后端，以及该后端能运行本项目使用的 `PP-OCRv5_mobile_det` 和 `PP-OCRv5_server_rec`。上面的 Windows CUDA 安装命令适用于 NVIDIA。 [PaddleX 多硬件指南](https://paddlepaddle.github.io/PaddleX/3.7/en/other_devices_support/multi_devices_use_guide.html) · [PaddlePaddle 自定义设备后端](https://github.com/PaddlePaddle/PaddleCustomDevice)

按硬件指南在其支持的系统、Python 和驱动环境里安装 PaddlePaddle，再在本项目源码目录运行 `python -m pip install ".[ocr]"`。启动时指定该后端的设备名，例如 `photoscore-lyrics-ocr --device npu:0`，然后实际扫描一次。设备适配取决于后端和模型版本。未确认适配时可使用 CPU，或让桌面端连接另一台机器上的兼容 OCR 服务。

#### Docker Compose（CPU）

用 Docker Compose 部署时，在同一源码目录构建 Linux x86-64 CPU 镜像。

```sh
docker compose build
```


### 3. OCR 启动

在仓库目录执行所选环境的启动命令，保持该窗口运行。看到服务监听 8872 后，再打开客户端。

#### Windows CPU

```powershell
.\.venv-ocr\Scripts\photoscore-lyrics-ocr.exe
```

#### Windows NVIDIA GPU

每次打开新的 PowerShell 窗口启动时，先从该虚拟环境找出 CUDA 和 cuDNN 的 DLL 目录，并加入本窗口的 `PATH`。OCR 服务会继承这些路径。

```powershell
$ocrPython = '.\.venv-ocr-gpu\Scripts\python.exe'
$ocrSitePackages = & $ocrPython -c "import sysconfig; print(sysconfig.get_path('purelib'))"
$ocrDllDirs = Get-ChildItem -LiteralPath (Join-Path $ocrSitePackages 'nvidia') -Recurse -File -Filter '*.dll' -ErrorAction Stop |
    Select-Object -ExpandProperty DirectoryName | Sort-Object -Unique
if (-not $ocrDllDirs) { throw 'CUDA DLLs were not found in the OCR environment.' }
$env:Path = ($ocrDllDirs -join ';') + ';' + $env:Path
.\.venv-ocr-gpu\Scripts\photoscore-lyrics-ocr.exe --device gpu:0
```

服务启动后，在客户端实际扫一条谱表验证 GPU 推理。`/health` 只检查服务是否响应。如果首次扫描时出现 `Could not locate cublasLt64_13.dll` 或 `Cannot load symbol cublasLtGetVersion`，确认完成了 GPU 安装，并在同一个 PowerShell 窗口执行上述整段命令。

使用非 CUDA 后端时，参照[其他 GPU 与加速器](#其他-gpu-与加速器)启动服务。

#### Docker Compose（CPU）

服务端口映射到本机回环地址，模型保存在命名卷。

```sh
docker compose up -d
docker compose logs ocr
```

可在另一个窗口调用健康检查。模型加载完成后会返回 `{"status":"ok","protocol":1}`。

```powershell
Invoke-RestMethod http://127.0.0.1:8872/health
```

#### 已有OCR服务

激活已有的 PaddleOCR 环境，在 `paddle_ocr_server.py` 所在目录运行 `python .\paddle_ocr_server.py --port 8872 --device cpu`。若该环境使用 Windows CUDA 13 GPU 包，将上面 GPU 小节中的 `$ocrPython` 设为 `python`，执行到设置 `$env:Path` 为止，再运行 `python .\paddle_ocr_server.py --port 8872 --device gpu:0`。健康检查会返回包含 `lyrics=` 的纯文本。一个端口由一种服务监听。

### 4. 软件本体部署

下载 `PhotoScore-Lyrics-v版本号-windows-x64.zip`，完整解压到一个目录。保留 `Start-PhotoScore-Lyrics.bat`、同名的 PowerShell 脚本和 `app` 文件夹。Windows 发布包包含桌面端运行时和 PDF 渲染器。 [下载 Windows 发布包](https://github.com/ACC1223/photoscore-lyrics/releases/latest)

### 5. 启动

双击 `Start-PhotoScore-Lyrics.bat`。它先对配置地址发出 OCR 健康检查，识别本项目的 JSON 接口。服务就绪后打开校订器。服务未接通，或接通后接口格式不兼容时，会分别提示并退出。

如果使用了其他服务端口或远程 HTTPS 地址，可以在 PowerShell 中设置地址后启动 BAT。服务开启了令牌验证时，在启动前为客户端设置同一个 `LYRIC_OCR_TOKEN`。

```powershell
$env:LYRIC_OCR_URL = "http://127.0.0.1:8873"
.\Start-PhotoScore-Lyrics.bat
```

## OCR 模型与端口

- 第一次启动会从 PaddleX 的 BOS 模型源下载 `PP-OCRv5_mobile_det` 和 `PP-OCRv5_server_rec`。原生服务的默认模型缓存为 `~/.photoscore-lyrics/ocr-models`，可用 `PADDLE_PDX_CACHE_HOME` 指定位置。离线运行时，可将已解压的两个官方模型目录放在同一个父目录，并用 `photoscore-lyrics-ocr --models <父目录>` 启动。[PaddleX 模型下载表](https://paddlepaddle.github.io/PaddleX/3.7/pipeline_usage/tutorials/ocr_pipelines/OCR.html)
- 其他 PaddlePaddle 构建及其硬件要求见 [PaddlePaddle 安装说明](https://paddlepaddle.github.io/PaddleX/3.7/installation/paddlepaddle_install.html)。
- 可用 `--port` 更换服务端口。若服务在另一台机器上，可通过 SSH 把它的 8872 端口转发到本机，或由 HTTPS 反向代理转发。内置 `LYRIC_OCR_TOKEN` 可给识别接口加 Bearer 令牌，服务端与客户端启动时需设置相同的值。GitHub 仓库提供源代码，OCR 由部署并启动的服务接收。

## 从源码运行桌面端

源码版客户端需要 Tkinter、Pillow 和用于打开 PDF 的 pypdfium2。使用与 OCR 服务分开的终端和虚拟环境。

```powershell
py -3.13 -m venv .venv-client
.\.venv-client\Scripts\python.exe -m pip install ".[desktop]"
.\.venv-client\Scripts\photoscore-lyrics.exe
```

Linux 桌面版使用 `python3 -m venv .venv-client`，再通过 `.venv-client/bin/python -m pip install ".[desktop]"` 安装。若 Tkinter 缺失，请安装发行版的 Tkinter 软件包。入口为 `.venv-client/bin/photoscore-lyrics`。

可用工具栏的「OCR 服务」修改本次地址，也可以启动时传入 `--ocr-url` 或设置环境变量 `LYRIC_OCR_URL`。设置了令牌时，客户端会将令牌用于其启动时指定的服务地址。

## 构建 Windows 发布包

用带 Tcl/Tk 的 64 位 Windows Python 运行以下命令。脚本将 ZIP 写到 `dist`，并输出 SHA-256。

```powershell
py -3.13 -m venv .venv-release
.\.venv-release\Scripts\python.exe -m pip install "pyinstaller==6.22.3" "Pillow==13.0.0" "pypdfium2==5.15.2"
.\packaging\windows\build.ps1
```

## 校订与导出

桌面菜单「界面语言 / Language」可选简体中文或 English，重新打开软件后生效。OCR 识别语言在扫描对话框中单独选择。也可以从源码启动时传入 `--language en`，或在启动前设置 `PHOTOSCORE_LYRICS_LANGUAGE=en`，只覆盖本次启动的界面语言。

1. 在 PhotoScore 里正常另存为 V5 `Manscrpt` 类型的 OPT 文件。打开校订器并选择该文件。
2. Windows 上会尝试读取当前用户的 PhotoScore 扫描缓存。也可点「选择原谱」提供同页序的 PDF，单页谱可以提供图片。扫描时只把谱表下方的裁图发给配置的 OCR 服务，页面匹配、校订工程和 OPT 读写都在客户端完成。
3. 选择扫描范围和语言。中文歌里有 `La`、`oh` 时同时勾选中文和英文。重扫可选「保留并补充」或「用新扫描结果替换」。
4. 「待核对」表示已经挂到音符，文字的识别置信度偏低。「待挂接」表示需要确认目标音符。点任一和弦符头可给整组和弦挂字。按住 Shift 可连选歌词，批量应用或删除。
5. 「保存工程」保存为 `.lyrics.json`。工程引用原 OPT，移动工程时请一并保留原 OPT。点「另存 OPT」把第一段已挂接且无需核对的歌词写入新文件，再回 PhotoScore 打开副本。

跨声部复制和另存 OPT 的逐步操作见 [复制与导出歌词](USAGE.md)。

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

项目源码采用 [MIT 许可证](LICENSE)。PhotoScore 需从其发行方获得。OCR 服务借鉴了 [Audiveris-Bandscore](https://github.com/hibikiwtnb/audiveris-bandscore#3-建置與使用) 的端口部署方式，使用独立的接口协议，该项目引入外部OCR服务的架构给了我很大的灵感，在此致以真诚的感谢。
