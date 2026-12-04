# Orange Pi Zero 3W CAM1 / IMX219 bring-up

## Scope

The software camera path supports PNG snapshots and opt-in low-frame-rate preview.
This is not a claim that a particular Armbian kernel supports IMX219 on CAM1.
CSI requires a working sensor driver, board wiring/device tree, CSI receiver and
ISP/media pipeline. A video node alone does not establish that these are working.
Do not reuse a Radxa or Raspberry Pi overlay on this board.

## Read-only board evidence

Copy `tools/camera-diagnostics.py` onto the board and run:

```bash
sudo python3 camera-diagnostics.py
```

This reports IMX219 device-tree nodes, video capabilities/formats, media graphs,
available camera tools and relevant kernel logs. It does not scan I2C, start
capture, change boot files, restart services or touch robot motion.
Missing tools are reported explicitly. Online full-package installation includes
`ffmpeg` and `v4l-utils`; vendor libcamera/ISP support is not installed by guesswork.

Before any overlay or reboot, verify the exact board revision, CAM1 lane/power/
clock/reset wiring and running kernel's sensor bindings against the board sources.
Power off before touching the ribbon cable. Kernel/ISP integration and real-image
acceptance remain pending until board evidence and a captured image are available.

## Application acceptance

Deploy Drivers, Agent and Studio together; source changes do not update a previously
published image package automatically. The driver rejects non-PNG output for PNG
requests, excludes codec-only nodes, serializes capture and reaps timed-out children.
Actual capture errors are shown in Studio. Successful preview uses one replaceable
`camera-preview.png`, not photo history. Each client waits for a frame to finish,
then waits one second before requesting another. Leaving the page, hiding the tab
or encountering an error stops preview. This is not a high-frame-rate video stream.

First verify one image in Studio without enabling visual following or driving.
Then test preview start/stop, leaving the page, and missing/unavailable camera errors.
Camera testing does not require robotd initialization or policy enablement.

## Verified board path (2026-12-04)

On Armbian 26.11.3, kernel 6.6.98-vendor-sun60iw2, the installed device tree
already selects IMX219 on I2C11. Loading `imx219`, then `vin_v4l2` discovers it
and creates `/dev/video0`. No new overlay is needed; preserve the UART overlay.
The second configured IMX219 on I2C9 is absent on this one-camera setup.
After verifying this exact camera setup, module loading can be persisted with:

```bash
sudo install -m 0644 config/camera/imx219-sunxi.modules /etc/modules-load.d/zelux-camera-imx219.conf
```

This optional file is not installed for camera-less robots or other boards.
It requests only the two already-tested modules; it does not alter device trees.

This is a **multiplanar sunxi-vin** node, not the single-plane FFmpeg V4L2 path.
The Drivers worker selects input, video mode, format and buffers on one open fd,
starts the OS-provided `libAWIspApi.so` ISP 3A, captures 640x480 NV12, then converts
it to PNG. Native ISP code runs in a bounded subprocess, not inside the Agent.
Missing ISP support is an error, not a claim of a working camera. No vendor
binary is redistributed by this implementation.

Real frames have been captured, including under the non-root `zelux` account.
However, the OS ISP library reports missing IMX219 tuning and falls back to
OV13850 tuning: the image has a strong pink cast. Color/tuning acceptance is
**not complete**. Do not hide this with an arbitrary software color filter.
Only basic snapshots/low-rate preview are being brought up, not calibrated vision.

Two earlier board disconnects are not yet explained. Split module load, input,
format and frame tests subsequently succeeded; that does not establish the
cause of the disconnects. Avoid broad `v4l2-ctl --all` during bring-up and collect
kernel logs if another disconnect occurs.
