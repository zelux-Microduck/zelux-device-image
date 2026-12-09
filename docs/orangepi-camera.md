# Orange Pi Zero 3W CAM1 / IMX219 bring-up

## Scope

The software camera path supports PNG snapshots and opt-in continuous MJPEG preview
on sunxi-vin. The preview target is 640×480 at 10 FPS.
CSI requires a working sensor driver, board wiring/device tree, CSI receiver and
ISP/media pipeline. A video node alone does not establish that these are working.
Do not reuse a Radxa or Raspberry Pi overlay on this board.

## Selecting a camera

Existing installations discover a capture device automatically. With multiple
cameras, set `device` under `[camera]` in `/etc/zelux/zelux.toml` and restart
`zeluxd`. Use the capture device listed by `v4l2-ctl --list-devices`, or its
stable USB symlink under `/dev/v4l/by-id/`. The V4L2 driver uses that same
device for snapshots and preview. If it is disconnected, Studio reports it
unavailable. Remove the setting to restore automatic selection.

## Read-only board evidence

From the checkout or the extracted installation package, run

```bash
sudo python3 tools/camera-diagnostics.py
```

This reports IMX219 device-tree nodes, video capabilities/formats, media graphs,
available camera tools and relevant kernel logs. It does not scan I2C, start
capture, change boot files, restart services or touch robot motion.
Missing tools are reported explicitly. Online full-package installation includes
`ffmpeg` and `v4l-utils`; vendor libcamera/ISP support is not installed by guesswork.

Before any overlay or reboot, verify the exact board revision, CAM1 lane/power/
clock/reset wiring and running kernel's sensor bindings against the board sources.
Power off before touching the ribbon cable.

## Application acceptance

Deploy Drivers, Agent and Studio together; source changes do not update a previously
published image package automatically. The driver rejects non-PNG output for PNG
requests, excludes codec-only nodes, serializes capture and reaps timed-out children.
The authenticated `/api/camera/stream` endpoint streams JPEG frames from the
selected driver. On sunxi-vin the driver starts an isolated VIN/ISP worker and
an FFmpeg encoder. Single-plane V4L2 cameras such as USB UVC use FFmpeg directly.
Libcamera still-image tools also support snapshots in automatic mode. Studio
uses the reported snapshot and preview capabilities independently.
Preview frames stay out of photo history, and the existing PNG preview endpoint
remains available for older clients. Only one capture may own the camera at a
time; snapshots and additional viewers receive a busy error during preview.
Leaving the page, hiding the tab, losing the control connection or pressing stop
disconnects the stream. The server terminates and reaps both child processes,
with a bounded wait and forced-kill fallback. Preview never initializes robotd or
enables a policy. The verified ISP runtime remains scoped to the capture worker.
Response teardown is shielded from disconnect cancellation, including failure
during HTTP send. Driver cleanup runs in its own task and retains the camera
lock until child teardown finishes; stdout pipes are drained during reaping to
avoid an exited subprocess waiting on a full pipe. A snapshot immediately after
stop waits up to five seconds for camera ownership. Successful capability probes
are cached; a failed probe never selects generic V4L2 capture as a fallback.

First verify one image in Studio without enabling visual following or driving.
Then test preview start/stop, leaving the page, and missing/unavailable camera errors.
Camera testing does not require robotd initialization or policy enablement.
Verify measured FPS/latency, CPU/temperature, a second viewer's busy response,
snapshot after stopping, reconnect, and unchanged robot control-loop performance
before claiming the 10 FPS target is achieved.
Repeat preview -> stop -> snapshot -> preview for at least ten cycles, including
immediate clicks, tab hiding and navigation away. Confirm no orphaned camera
worker/encoder remains after stop and preserve real board logs if any step fails.

On 2026-12-09 an Orange Pi Zero 3W running kernel `6.6.98-vendor-sun60iw2`
detected the CAM1 IMX219 as `vin_video0` at `/dev/video0`. Two authenticated
MJPEG sessions delivered their first frames in about 3.2 seconds and ran at
5.0–5.2 FPS over short samples of 15 and 6 frames. Between sessions, Studio's
snapshot command saved a 640×480 PNG to photo history. The camera was released
after the second session. This check used the system ISP. Color accuracy and
sustained frame rate still need separate measurements.

## Verified board path (2026-12-04)

### Opt-in installer preparation (source update 2026-12-05)

On the verified Orange Pi Zero 3W / `6.6.98-vendor-sun60iw2` setup, use:

```bash
sudo bash install.sh --camera imx219-cam1
```

This option is in the updated installer source, **not in the already-published
1.1.0 r2 archive**. Do not expect the old archive to recognize it; a future built
package must include this change. Camera-less installations omit the option.
The installer checks detected board identity, kernel and both installed modules
before changes, backs up `/etc/modules-load.d/zelux-camera-imx219.conf`, then
loads `imx219` followed by `vin_v4l2`, then persists the module order once CAM1
appears. It identifies CAM1 by the kernel's `vin_video0` capture name in sysfs.
This works when a USB camera owns `/dev/video0` and CAM1 receives a different
device number. Missing modules, a conflicting configuration, a failed load or
an absent CAM1 capture node fail preparation. The installer preserves an
equivalent modules-load file, including its comments. [Vendor VIN driver](https://github.com/orangepi-xunlong/linux-orangepi/blob/2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f/bsp/drivers/vin/vin-video/vin_video.c#L5383-L5400)
No DT/UART edits, motion commands or automatic reboots occur. Rollback restores
the config but deliberately does not unload kernel modules. A video node is not
frame acceptance: test real frames and reboot persistence separately.
`--dry-run --camera imx219-cam1` probes module availability without loading or
writing anything. Other kernels/boards need separate validation.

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
The stock OS ISP library lacks IMX219 tuning and falls back to OV13850, producing
a strong pink cast. The isolated IMX219 runtime below corrects that profile
selection; no arbitrary RGB/chroma filter is applied. Visual color acceptance
is distinct from calibrated machine vision: no color chart or measured sensor
calibration has been performed.

Two earlier board disconnects are not yet explained. Split module load, input,
format and frame tests subsequently succeeded; that does not establish the
cause of the disconnects. Avoid broad `v4l2-ctl --all` during bring-up and collect
kernel logs if another disconnect occurs.

## IMX219 color correction (2026-12-04)

`tools/build-imx219-isp.py` builds a camera-only ISP602 runtime from the public
`radxa/allwinner-isp6xx` source at commit
`516fd7443810e0807b289829dbae1ae5a62e0cb5`. It verifies the source archive's
SHA256, uses upstream A733 IMX219 1080p tuning, and adjusts **only** that profile's
lookup frame-interval field from 30 to 1. The vendor pipeline reports 1 for this
lookup despite streaming near 30 fps. Without the adjustment the exact 1080p
profile is missed. No sensor frame rate or servo/IMU configuration is changed.

Build on ARM64 Linux with a C compiler, without root:

```bash
python3 tools/build-imx219-isp.py --output /tmp/zelux-imx219-isp
python3 tools/build-imx219-isp.py --output /tmp/zelux-imx219-isp --build
```

The first invocation is preview-only. `--source-archive /path/to/source.tar.gz`
supports offline builds with the same mandatory checksum verification. The tool
refuses to overwrite an existing output directory. A build produces three
libraries and `manifest.json`, not a system-wide package installation. Upstream
licenses/redistribution terms still apply; vendor libraries are not checked into
this repository.

Test a candidate with a per-process `LD_LIBRARY_PATH` before enabling it. On the
verified board, the ISP log must contain:

```text
find imx219_1920_1080_1_0 [imx219_1080p_isp_cfg] isp config
```

After actual image acceptance, install the files into a root-owned versioned
directory under `/opt/zelux/camera/isp602/` and point its `current` symlink to that
directory. The Drivers adapter validates `manifest.json` and all three library
hashes before adding this directory to **only** the camera worker's library
search path. Agent, FFmpeg and other services keep their normal libraries.
Install Drivers with this support before enabling the runtime. Restart only
`zeluxd`, after confirming the robot is relaxed and policy is disabled; do not
restart robotd, run motion, replace `/usr/lib` files or edit boot overlays.

To roll back, stop preview and restore the prior `current` link. If no prior
runtime existed, unlink only `/opt/zelux/camera/isp602/current`; the stock OS
library (and its known pink cast) will be used on the next capture. Versioned
libraries can remain in place. Keep the pre-change driver backup separately.

Three consecutive authenticated Studio preview captures succeeded after this
change, with visibly improved wall/door colors. This does not establish accurate
colorimetry, lens-shading correction for every module, or long-term stability.
