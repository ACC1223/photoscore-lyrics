# PhotoScore Lyrics

[简体中文 README](README.md) · [English user guide](USAGE.en.md)

Recognize lyrics from score images and attach them to existing notes in PhotoScore OPT files. Install the desktop editor and PaddleOCR service separately. They communicate over HTTP. You can scan Simplified Chinese, Traditional Chinese, English, and Japanese, including lines that mix languages.

- Scan the entire score, one page, or one staff. Review, add, move, apply, and delete lyrics.
- When rescanning, keep existing results and fill gaps, or replace the results in the selected area.
- Save multiple verses and lyric extensions in a project. Copy lyrics between voices by rhythm and write verse 1 into an OPT copy.

See the [architecture notes in Chinese](ARCHITECTURE.md) for how the editor matches score pages, attaches OCR results, and writes OPT copies.

## Quick start

### Deploy with an AI assistant

Give the following prompt to an AI assistant with access to your local terminal.

```text
Deploy the PhotoScore Lyrics desktop editor and the PaddleOCR HTTP service on this computer. Follow the README at https://github.com/ACC1223/photoscore-lyrics and verify the installation.

1. Check the operating system, architecture, Python, Docker, GPU, and driver. Check for an existing service and see whether port 8872 is in use.
2. Reuse a healthy, compatible lyric OCR service if available. For a new installation, use an acceleration backend supported by this system and hardware, or use the CPU. Install dependencies in an isolated environment and start the service as described in the README. If port 8872 is occupied, use a free port and set the client's LYRIC_OCR_URL.
3. On Windows x64, download the release ZIP from GitHub and extract it in full. On other platforms, run the desktop editor from source.
4. Check /health, then send a test PNG containing text to verify recognition. If the desktop is available, launch the editor and make sure it opens. Leave the OCR service running. Report the setup method, install location, service URL, restart commands, and verification results.
```

### 1. Requirements

- The Windows x64 desktop package runs after extraction. Prepare a V5 OPT file saved normally in PhotoScore, plus the matching score PDF, a single-page image, or the local PhotoScore scan cache.
- Run the OCR service on this computer or another machine. The Windows quick-start instructions use 64-bit Python 3.13 and cover CPU and NVIDIA CUDA. Other accelerators require a compatible PaddlePaddle backend. The Docker Compose setup uses the CPU. The service downloads its models on its first start.
- The default local service URL is `http://127.0.0.1:8872`.

### 2. Install the OCR service

Clone the repository or download and extract the source ZIP. Run the installation commands from the repository directory. [Source repository](https://github.com/ACC1223/photoscore-lyrics)

```sh
git clone https://github.com/ACC1223/photoscore-lyrics.git
cd photoscore-lyrics
```

#### Windows CPU

In PowerShell, create a virtual environment and install the CPU version of PaddlePaddle and this project's OCR service.

```powershell
py -3.13 -m venv .venv-ocr
.\.venv-ocr\Scripts\python.exe -m pip install paddlepaddle==3.3.0 --index-url https://www.paddlepaddle.org.cn/packages/stable/cpu/
.\.venv-ocr\Scripts\python.exe -m pip install ".[ocr]"
```

#### Windows NVIDIA GPU

Run `nvidia-smi`. Check that it lists the GPU and shows a `CUDA Version` of at least 13.0. Update the NVIDIA driver or use the CPU setup if necessary. The commands below use the official PaddlePaddle 3.4.0 package for CUDA 13. Pip installs the CUDA runtime libraries. [Windows CUDA 13 wheels](https://www.paddlepaddle.org.cn/packages/stable/cu130/paddlepaddle-gpu/) · [NVIDIA CUDA compatibility](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html)

Run these commands in PowerShell from the repository directory. Use separate environments for the CPU and GPU packages.

```powershell
py -3.13 -m venv .venv-ocr-gpu
.\.venv-ocr-gpu\Scripts\python.exe -m pip install paddlepaddle-gpu==3.4.0 --index-url https://www.paddlepaddle.org.cn/packages/stable/cu130/ --extra-index-url https://pypi.org/simple
.\.venv-ocr-gpu\Scripts\python.exe -m pip install ".[ocr]"
```

#### Other GPUs and accelerators

PaddleX provides instructions for Ascend NPUs, Kunlunxin XPUs, Cambricon MLUs, Hygon DCUs, and Enflame GCUs. For AMD or Intel GPUs, check that a PaddlePaddle backend supports your operating system and device and can run both `PP-OCRv5_mobile_det` and `PP-OCRv5_server_rec`. [PaddleX hardware guides](https://paddlepaddle.github.io/PaddleX/3.7/en/other_devices_support/multi_devices_use_guide.html) · [PaddlePaddle custom device backends](https://github.com/PaddlePaddle/PaddleCustomDevice)

Install PaddlePaddle in the system, Python, and driver environment specified by the hardware guide. From this repository, run `python -m pip install ".[ocr]"`. Start the service with the backend's device name, for example `photoscore-lyrics-ocr --device npu:0`, and verify it with a scan. Use the CPU or a compatible remote OCR service when a supported hardware configuration is unavailable.

#### Docker Compose (CPU)

Build the Linux x86-64 CPU image from the source directory.

```sh
docker compose build
```

### 3. Start the OCR service

Run the command for your setup from the repository directory. Leave the service running and open the editor after it starts listening on port 8872.

#### Windows CPU

```powershell
.\.venv-ocr\Scripts\photoscore-lyrics-ocr.exe
```

#### Windows NVIDIA GPU

In each new PowerShell session, find the CUDA and cuDNN DLL directories in the GPU environment and add them to that session's `PATH`. The OCR service inherits those paths.

```powershell
$ocrPython = '.\.venv-ocr-gpu\Scripts\python.exe'
$ocrSitePackages = & $ocrPython -c "import sysconfig; print(sysconfig.get_path('purelib'))"
$ocrDllDirs = Get-ChildItem -LiteralPath (Join-Path $ocrSitePackages 'nvidia') -Recurse -File -Filter '*.dll' -ErrorAction Stop |
    Select-Object -ExpandProperty DirectoryName | Sort-Object -Unique
if (-not $ocrDllDirs) { throw 'CUDA DLLs were not found in the OCR environment.' }

$env:Path = ($ocrDllDirs -join ';') + ';' + $env:Path
.\.venv-ocr-gpu\Scripts\photoscore-lyrics-ocr.exe --device gpu:0
```

Scan a staff in the editor to verify GPU inference. The health endpoint only verifies that the service responds. If the first scan reports `Could not locate cublasLt64_13.dll` or `Cannot load symbol cublasLtGetVersion`, verify the GPU installation and run the full block above in a single PowerShell window.

For a non-CUDA backend, follow the instructions under [Other GPUs and accelerators](#other-gpus-and-accelerators).

#### Docker Compose (CPU)

The port is bound to the loopback address. Docker stores the models in a named volume.

```sh
docker compose up -d
docker compose logs ocr
```

From another terminal, check the service. Once the models have loaded, the response is `{"status":"ok","protocol":1}`.

```powershell
Invoke-RestMethod http://127.0.0.1:8872/health
```

#### Existing OCR service

Activate the existing PaddleOCR environment and run `python .\paddle_ocr_server.py --port 8872 --device cpu` from the directory containing that script. For a Windows CUDA 13 environment, set `$ocrPython = 'python'` in the GPU block above, run through the line that sets `$env:Path`, and then run `python .\paddle_ocr_server.py --port 8872 --device gpu:0`. A compatible service returns a plain-text health response containing `lyrics=`. Run one service per port.

### 4. Install the desktop editor

Download `PhotoScore-Lyrics-v<version>-windows-x64.zip` and extract the entire archive. Keep `Start-PhotoScore-Lyrics.bat`, the PowerShell script with the same name, and the `app` folder together. The Windows package includes the desktop runtime and PDF renderer. [Windows releases](https://github.com/ACC1223/photoscore-lyrics/releases/latest)

### 5. Launch the editor

Double-click `Start-PhotoScore-Lyrics.bat`. The launcher checks the configured OCR service and opens the editor once it is ready. It reports connection failures and incompatible responses before exiting.

For a different service port or a remote HTTPS service, set the URL in PowerShell before running the launcher. Set `LYRIC_OCR_TOKEN` to the same token used by the server if it requires authentication.

```powershell
$env:LYRIC_OCR_URL = "http://127.0.0.1:8873"
.\Start-PhotoScore-Lyrics.bat
```

### Interface language

Choose **English** or **简体中文** from **界面语言 / Language**, then reopen the editor to apply the preference. For a one-time override, run the desktop command with `--language en` or set `PHOTOSCORE_LYRICS_LANGUAGE=en` before launching. Use `zh` for Simplified Chinese. Choose the languages for lyric recognition separately in the scan dialog.

## OCR models and ports

- On the first start, the service downloads `PP-OCRv5_mobile_det` and `PP-OCRv5_server_rec` from the PaddleX model repository. Its default cache is `~/.photoscore-lyrics/ocr-models`. Set `PADDLE_PDX_CACHE_HOME` to change it. To run offline, place both extracted model directories in the same folder and start the service with `photoscore-lyrics-ocr --models <folder>`. [PaddleX model downloads](https://paddlepaddle.github.io/PaddleX/3.7/pipeline_usage/tutorials/ocr_pipelines/OCR.html)
- See the [PaddlePaddle installation guide](https://paddlepaddle.github.io/PaddleX/3.7/installation/paddlepaddle_install.html) for other builds and hardware requirements.
- Set `--port` to change the service port. For a service on another machine, forward its port with SSH or use an HTTPS reverse proxy. To require a bearer token on recognition requests, set `LYRIC_OCR_TOKEN` to the same value when starting both the server and client.

## Run the desktop editor from source

Install Tkinter, Pillow, and pypdfium2 for PDF rendering. Use a separate terminal and virtual environment for the editor.

```powershell
py -3.13 -m venv .venv-client
.\.venv-client\Scripts\python.exe -m pip install ".[desktop]"
.\.venv-client\Scripts\photoscore-lyrics.exe --language en
```

On Linux, use `python3 -m venv .venv-client` and install with `.venv-client/bin/python -m pip install ".[desktop]"`. If Tkinter is missing, install your distribution's Tkinter package. Run the editor with `.venv-client/bin/photoscore-lyrics`.

Use **OCR Service…** to change the URL for the current session, or set it at startup with `--ocr-url` or `LYRIC_OCR_URL`. The client sends an authentication token only to the service address specified at startup.

## Build the Windows package

Use 64-bit Windows Python with Tcl/Tk. The build script writes a ZIP into `dist` and prints its SHA-256 hash.

```powershell
py -3.13 -m venv .venv-release
.\.venv-release\Scripts\python.exe -m pip install "pyinstaller==6.22.3" "Pillow==13.0.0" "pypdfium2==5.15.2"
.\packaging\windows\build.ps1
```

## Review and export lyrics

1. In PhotoScore, save the score as a regular V5 `Manscrpt` OPT file. Open it in the lyric editor with **Open OPT…**.
2. On Windows, the editor looks for your local PhotoScore scan cache. You can also use **Source Score…** to select a PDF in the same page order or an image for a single-page score. The editor sends only the crops below the staves to the OCR service. It matches pages, edits projects, and reads and writes OPT files locally.
3. Choose the scan scope and recognition languages. For Chinese lyrics with words such as `La` or `oh`, select both Chinese and English. On a rescan, choose **Keep and fill gaps** or **Replace with new scan**.
4. **Needs review** marks text already attached to a note with low recognition confidence. **Unassigned** marks lyrics that still need a note. Click any notehead in a chord to attach lyrics to the whole chord. Hold Shift to select a range of lyrics for **Apply** or **Delete**.
5. Use **Save Project…** to save a `.lyrics.json` project. It refers to the original OPT file, so keep that file with the project when moving it. Use **Save OPT Copy…** to write attached verse 1 lyrics that need no review to a new file, then open that copy in PhotoScore.

See [Copy and export lyrics](USAGE.en.md) for instructions on copying between voices and saving an OPT copy.

## HTTP API

- `GET /health` returns the service status and protocol version.
- `POST /v1/ocr` accepts raw PNG bytes with `Content-Type: image/png`. The limit per image is 12 MiB and 24 million pixels.
- A response looks like `{"protocol":1,"words":[{"text":"La","bounds":[12,8,40,22],"confidence":0.98,"line":0}]}`. The four coordinates are the left, top, right, and bottom bounds within the crop.

```sh
curl --fail-with-body -H 'Content-Type: image/png' \
  --data-binary '@staff-lyrics.png' http://127.0.0.1:8872/v1/ocr
```

## Tests and license

Run `python -m unittest discover -s tests -t .` in an environment with the project dependencies installed. The OCR HTTP tests also require FastAPI and Uvicorn.

The source code is available under the [MIT License](LICENSE). Obtain PhotoScore from its publisher. Thanks to [Audiveris-Bandscore](https://github.com/hibikiwtnb/audiveris-bandscore#3-建置與使用) for inspiring the architecture of a separately deployed OCR service. This project uses its own protocol.
