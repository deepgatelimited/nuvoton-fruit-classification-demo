# Vendor code

Board support copied from Nuvoton, under Apache-2.0 (see `LICENSE`). It is kept as Nuvoton wrote it, so it can be compared with the originals and updated from them.

| Here | Origin |
| --- | --- |
| `BoardInit.*`, `board_config.h`, `mpu_config_M55M1.h`, `NPU/`, `ProfilerCounter/`, `Device/ImageSensor/`, `Device/include/` | [OpenNuvoton/NuML_Toolkit](https://github.com/OpenNuvoton/NuML_Toolkit) at `34ffb23`, `NuML_TFLM_Tool/templates/M55M1/NuGestureAI-M55M1/imgclass_template/NN_ImgClassInference` |
| `GCC/gcc.ld` | Same template, `link_script/gcc/gcc.ld` |
| `Device/VCOM/` | [OpenNuvoton/M55M1BSP](https://github.com/OpenNuvoton/M55M1BSP) V3.01.005, `SampleCode/StdDriver/HSUSBD_VCOM_SerialEmulator` |

## Changes

Every change to a file in this folder gets a line here.

- `BoardInit.cpp`: SD card setup removed. The line `#define HYPERRAM_SPIM_PORT SPIM0` removed: nothing used it.
- `GCC/gcc.ld`: `.ramfunc` is kept in ITCM. The self-update routine runs from there.
- `Device/VCOM/vcom_serial.c`: `VCOM_LineCoding` returns at once. There is no UART behind the USB port.

## Left out of the template

USB video, the HM1055 sensor driver, loading a model from the SD card, and the LCD code. This board and this demo use none of them.

`firmware/app/main.cpp` is our own file. The template has no `main.cpp`: Nuvoton's tool generates one from `NuML_TFLM_Tool/imgclass_codegen/main_cpp_tmpl.jinja2`, and ours started from that.
