#!/usr/bin/env python3
"""Check prerequisites or build the D1 audio codec modules for the running Orange Pi kernel."""
import argparse
import gzip
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile


CODECS = Path("sound/soc/codecs")
SOURCES = ("tlv320aic3x.c", "tlv320aic3x.h", "tlv320aic3x-i2c.c")
MODULES = ("snd-soc-tlv320aic3x", "snd-soc-tlv320aic3x-i2c")


def config_values(text):
    return dict(re.findall(r"^(CONFIG_\w+)=(\w+)$", text, re.MULTILINE))


def preflight(release, headers, source):
    issues = []
    compatible = Path("/proc/device-tree/compatible")
    if not compatible.is_file() or b"xunlong,orangepi-zero3w" not in compatible.read_bytes().split(b"\0"):
        issues.append("Expected Orange Pi Zero 3W in the running device tree")
    if platform.machine() != "aarch64" or not release.endswith("-vendor-sun60iw2"):
        issues.append("Expected the native arm64 Armbian vendor-sun60iw2 kernel")
    for tool in ("make", "modinfo"):
        if not shutil.which(tool):
            issues.append(f"Missing build tool: {tool}")
    if not shutil.which("cc") and not shutil.which("gcc"):
        issues.append("Missing native C compiler")
    for relative in ("Makefile", "scripts/Makefile.build", "include/generated/autoconf.h", "Module.symvers"):
        path = headers / relative
        if not path.is_file() or not path.stat().st_size:
            issues.append(f"Missing from the running kernel's build tree: {path}")
    header_release = headers / "include/config/kernel.release"
    if not header_release.is_file() or header_release.read_text().strip() != release:
        issues.append(f"Expected {header_release} to contain {release}")
    proc_config = Path("/proc/config.gz")
    boot_config = Path("/boot") / f"config-{release}"
    if proc_config.is_file():
        with gzip.open(proc_config, "rt") as stream:
            cfg = config_values(stream.read())
    elif boot_config.is_file():
        cfg = config_values(boot_config.read_text())
    else:
        cfg = {}
        issues.append("Could not read the running kernel config from /proc/config.gz or /boot")
    if cfg:
        for name in ("CONFIG_MODULES", "CONFIG_I2C", "CONFIG_REGMAP_I2C", "CONFIG_SND_SOC"):
            if cfg.get(name) not in ("y", "m"):
                issues.append(f"Kernel prerequisite disabled: {name}")
        for name in ("CONFIG_SND_SOC_TLV320AIC3X", "CONFIG_SND_SOC_TLV320AIC3X_I2C"):
            if cfg.get(name) in ("y", "m"):
                issues.append(f"{name} is enabled; check the distribution codec modules first")
        if cfg.get("CONFIG_MODULE_SIG_FORCE") == "y":
            print("NOTE: this kernel requires trusted module signatures before loading.")
        auto_conf = headers / "include/config/auto.conf"
        if auto_conf.is_file():
            build_cfg = config_values(auto_conf.read_text())
            for name in ("CONFIG_MODVERSIONS", "CONFIG_SMP", "CONFIG_MODULE_UNLOAD", "CONFIG_PREEMPT",
                         "CONFIG_PREEMPT_DYNAMIC", "CONFIG_ARM64"):
                if cfg.get(name) != build_cfg.get(name):
                    issues.append(f"Build tree disagrees with running config: {name}")
    for name in SOURCES:
        if not (source / CODECS / name).is_file():
            issues.append(f"Missing codec source: {source / CODECS / name}")
    if (source / "Makefile").is_file():
        makefile = (source / "Makefile").read_text(errors="replace")
        parts = dict(re.findall(r"^(VERSION|PATCHLEVEL|SUBLEVEL)\s*=\s*(\d+)\s*$", makefile, re.MULTILINE))
        if len(parts) == 3:
            version = ".".join(parts[key] for key in ("VERSION", "PATCHLEVEL", "SUBLEVEL"))
            if version != release.split("-")[0]:
                issues.append(f"Source version {version} disagrees with the running kernel {release}")
    return issues


def build(release, headers, source, output):
    if output.exists():
        raise ValueError(f"Output already exists: {output}. Choose a new directory.")
    with tempfile.TemporaryDirectory(prefix="zelux-aic3x-") as temp:
        work = Path(temp)
        for name in SOURCES:
            shutil.copyfile(source / CODECS / name, work / name)
        (work / "Makefile").write_text(
            "obj-m += snd-soc-tlv320aic3x.o snd-soc-tlv320aic3x-i2c.o\n"
            "snd-soc-tlv320aic3x-y := tlv320aic3x.o\n"
            "snd-soc-tlv320aic3x-i2c-y := tlv320aic3x-i2c.o\n"
        )
        env = os.environ.copy()
        env.pop("KBUILD_MODPOST_WARN", None)
        subprocess.run(["make", "-C", str(headers), f"M={work}", "modules"], env=env, check=True)
        digests = []
        for module in MODULES:
            ko = work / f"{module}.ko"
            info = subprocess.check_output(["modinfo", "-F", "vermagic", ko], text=True).split()
            if not info or info[0] != release:
                raise ValueError(f"Kernel release mismatch in {ko.name}: {info}")
            digests.append(f"{hashlib.sha256(ko.read_bytes()).hexdigest()}  {ko.name}\n")
        aliases = subprocess.check_output(["modinfo", "-F", "alias", work / f"{MODULES[1]}.ko"], text=True)
        if "ti,tlv320aic3104" not in aliases:
            raise ValueError("Built I2C module lacks the D1 codec device-tree alias")
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".aic3x-") as staging:
            payload = Path(staging) / "modules"
            payload.mkdir()
            for module in MODULES:
                shutil.copyfile(work / f"{module}.ko", payload / f"{module}.ko")
            (payload / "SHA256SUMS").write_text("".join(digests))
            payload.rename(output)


def main():
    # Debian installs modinfo in sbin, outside a regular SSH user's default PATH.
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", ""), "/usr/sbin", "/sbin"])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-tree", type=Path, help="matching vendor kernel sources (default: running kernel's source/build tree)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="read-only prerequisite check (default)")
    mode.add_argument("--output", type=Path, help="build + validate modules into a new output directory")
    args = parser.parse_args()
    release = platform.release()
    kernel = Path("/lib/modules") / release
    headers = (kernel / "build").resolve()
    source = args.source_tree
    if source is None:
        source = kernel / "source"
        if not (source / CODECS / SOURCES[0]).is_file():
            source = headers
    source = source.resolve()
    print(f"kernel={release}\nheaders={headers}\nsource={source}", flush=True)
    issues = preflight(release, headers, source)
    if issues:
        for message in issues:
            print(f"MISSING: {message}", file=sys.stderr)
        return 1
    if args.output is not None:
        output = args.output.resolve()
        build(release, headers, source, output)
        print(f"Built and verified: {output}")
    else:
        print("Build prerequisites found.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
