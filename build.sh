#!/bin/bash

# Initialize git submodules
git submodule update --init --recursive || true

export WDIR="$(dirname $(readlink -f $0))" && cd "$WDIR"
export MERGE_CONFIG="${WDIR}/kernel_platform/common/scripts/kconfig/merge_config.sh"

# ccache - keep the cache outside of out/ so it survives clean builds and can
# be persisted by CI between runs.
export USE_CCACHE="${USE_CCACHE:-1}"
if [ "$USE_CCACHE" = "1" ]; then
    if ! command -v ccache >/dev/null 2>&1; then
        echo -e "[-] Error: ccache is not installed. Install it or set USE_CCACHE=0\n" >&2
        exit 1
    fi

    export CCACHE_DIR="${CCACHE_DIR:-${WDIR}/.ccache}"
    export CCACHE_BASEDIR="${CCACHE_BASEDIR:-${WDIR}}"
    export CCACHE_COMPILERCHECK="${CCACHE_COMPILERCHECK:-content}"
    export CCACHE_SLOPPINESS="${CCACHE_SLOPPINESS:-time_macros}"
    export CCACHE_COMPRESS="${CCACHE_COMPRESS:-true}"
    export CCACHE_COMPRESSLEVEL="${CCACHE_COMPRESSLEVEL:-6}"
    export CCACHE_MAXSIZE="${CCACHE_MAXSIZE:-2G}"
    # Keep ccache available inside the restricted hermetic toolchain PATH.
    export ADDITIONAL_HOST_TOOLS="${ADDITIONAL_HOST_TOOLS:-} ccache"

    mkdir -p "$CCACHE_DIR"
    ccache --max-size="$CCACHE_MAXSIZE" >/dev/null 2>&1 || true
    ccache -z >/dev/null 2>&1 || true
    trap 'ccache --show-stats || true' EXIT

    echo -e "[+] ccache enabled (dir: ${CCACHE_DIR}, max: ${CCACHE_MAXSIZE})\n"
fi

rm -rf "${WDIR}/dist" "${WDIR}/out" \
    "${WDIR}/boot.img" "${WDIR}/Image" "${WDIR}/AnyKernel3-"*.zip \
    && mkdir -p "${WDIR}/dist"

# Download and install Toolchain
if [ ! -d "${WDIR}/kernel_platform/prebuilts" ]; then
    echo -e "[+] Downloading and installing Toolchain...\n"
    if ! command -v rsync >/dev/null 2>&1 || ! command -v 7z >/dev/null 2>&1; then
        sudo apt update && sudo apt install -y rsync p7zip-full
    fi
    curl -fLO https://github.com/ravindu644/android_kernel_sm_x810/releases/download/toolchain/qcom-5.15-toolchain.tar.gz.zip || exit 1
    curl -fLO https://github.com/ravindu644/android_kernel_sm_x810/releases/download/toolchain/qcom-5.15-toolchain.tar.gz.z01 || exit 1
    7z x qcom-5.15-toolchain.tar.gz.zip && rm -f qcom-5.15-toolchain.tar.gz.zip qcom-5.15-toolchain.tar.gz.z01
    tar -xf qcom-5.15-toolchain.tar.gz && rm -f qcom-5.15-toolchain.tar.gz
    mv prebuilts "${WDIR}/kernel_platform" && chmod -R +x "${WDIR}/kernel_platform/prebuilts"
fi

echo -e "[+] Toolchain ready...\n"

# Integrate BakaSU (Multi-Manager KernelSU compatible with SuSFS v2.4.0)
cd "${WDIR}/kernel_platform/common"
rm -rf KernelSU-Next
if [ -L drivers/kernelsu ] && [ ! -e drivers/kernelsu ]; then
    rm -f drivers/kernelsu
fi
(
    set -o pipefail
    curl -LSs --fail "https://raw.githubusercontent.com/Baka-SU/BakaSU/main/kernel/setup.sh" | bash
) || exit 1
python3 "${WDIR}/tools/patch_bakasu_multimanager.py" "${WDIR}/kernel_platform/common/KernelSU" || exit 1
sh "${WDIR}/tools/add_sus_lineage_hide.sh" "${WDIR}/kernel_platform/common" || exit 1
sh "${WDIR}/tools/add_sus_lineage_hide.sh" --check "${WDIR}/kernel_platform/common" || exit 1
sh "${WDIR}/tools/selinux_hide_expand.sh" "${WDIR}/kernel_platform/common" || exit 1
sh "${WDIR}/tools/selinux_hide_expand.sh" --check "${WDIR}/kernel_platform/common" || exit 1
python3 "${WDIR}/tools/patch_selinux_hide_susfs.py" "${WDIR}/kernel_platform/common/KernelSU" || exit 1
python3 "${WDIR}/tools/patch_selinux_hide_susfs.py" --check "${WDIR}/kernel_platform/common/KernelSU" || exit 1
cd "${WDIR}"

# Integrate Baseband-guard
cd "${WDIR}/kernel_platform/common"
(
    set -o pipefail
    curl -LSs --fail "https://github.com/vc-teahouse/Baseband-guard/raw/main/setup.sh" | bash
) || exit 1
sed -i '/^config LSM$/,/^help$/{ /^[[:space:]]*default/ { /baseband_guard/! s/selinux/selinux,baseband_guard/ } }' \
    "${WDIR}/kernel_platform/common/security/Kconfig"
if ! grep -q "baseband_guard" "${WDIR}/kernel_platform/common/security/Kconfig"; then
    echo -e "[-] Error: failed to register baseband_guard in security/Kconfig\n" >&2
    exit 1
fi
cd "${WDIR}"

# Integrate NoMount
cd "${WDIR}/kernel_platform/common"
(
    set -o pipefail
    curl -LSs --fail "https://raw.githubusercontent.com/maxsteeel/nomount/refs/heads/dev/kernel/setup.sh" | bash -
) || exit 1
cd "${WDIR}"

#1. target config
export MODEL="a05s"
export PROJECT_NAME=${MODEL}
export REGION="eur"
export CARRIER="open"
export TARGET_BUILD_VARIANT="user"


#2. sm8550 common config
CHIPSET_NAME="sm6225"

export ANDROID_BUILD_TOP="${WDIR}"
export TARGET_PRODUCT=gki
export TARGET_BOARD_PLATFORM=gki

export ANDROID_PRODUCT_OUT=${ANDROID_BUILD_TOP}/out/target/product/${MODEL}
export OUT_DIR=${ANDROID_BUILD_TOP}/out/msm-${CHIPSET_NAME}-${CHIPSET_NAME}-${TARGET_PRODUCT}

# for Lcd(techpack) driver build
export KBUILD_EXTRA_SYMBOLS="${ANDROID_BUILD_TOP}/out/vendor/qcom/opensource/mmrm-driver/Module.symvers"

# for Audio(techpack) driver build
export MODNAME=audio_dlkm

# Run menuconfig only if you want to.
# It's better to use MAKE_MENUCONFIG=0 when everything is already properly enabled, disabled, or configured.
export MAKE_MENUCONFIG=0

HERMETIC_VALUE=1
if [ "$MAKE_MENUCONFIG" = "1" ]; then
    HERMETIC_VALUE=0
fi

# Set commit hash
export COMMIT_HASH=$(git rev-parse --short HEAD)

# Match stock A057GXXS8DYH1 UTS_RELEASE: setlocalversion appends -android13-8 + LOCALVERSION + -ab + BUILD_NUMBER
# (_setup_env.sh already sets stock GKI build-user@build-host)
export LOCALVERSION="-31192385"
export BUILD_NUMBER="A057GXXS8DYH1"

# custom build options
export GKI_BUILDSCRIPT="./kernel_platform/build/android/prepare_vendor.sh"
export BUILD_OPTIONS=(
    RECOMPILE_KERNEL=1
    SKIP_MRPROPER=1
    TRIM_NONLISTED_KMI=0
    KMI_ENFORCED=0
    HERMETIC_TOOLCHAIN=$HERMETIC_VALUE
    KMI_SYMBOL_LIST_STRICT_MODE=0
    BUILD_CHECK_FREEZED_ABI=0
    ABI_DEFINITION=""
    LTO="${LTO:-thin}"
    LOCALVERSION="${LOCALVERSION}"
    BUILD_NUMBER="${BUILD_NUMBER}"
)

#3. build kernel
env "${BUILD_OPTIONS[@]}" "${GKI_BUILDSCRIPT}" sec "${TARGET_PRODUCT}" || exit 1

#4. Copy compiled Image and built vendor kernel modules (.ko)
if [ -f "${OUT_DIR}/dist/Image" ]; then
    cp "${OUT_DIR}/dist/Image" "${WDIR}/dist/Image"
    cp "${OUT_DIR}/dist/Image" "${WDIR}/Image"
else
    echo -e "[-] Error: Image not found at ${OUT_DIR}/dist/Image\n" >&2
    exit 1
fi

MODULES_TAR="${WDIR}/vendor-modules-M145F-A05S-${COMMIT_HASH}.tar.gz"
rm -f "${WDIR}/vendor-modules-"*.tar.gz
mkdir -p "${WDIR}/dist/modules"
mapfile -t BUILT_MODULES < <(find "${OUT_DIR}/dist" -type f -name '*.ko' | sort)
if [ "${#BUILT_MODULES[@]}" -gt 0 ]; then
    cp -p "${BUILT_MODULES[@]}" "${WDIR}/dist/modules/"
    tar -czf "${MODULES_TAR}" -C "${WDIR}/dist/modules" .
    echo -e "[+] Packaged ${#BUILT_MODULES[@]} modules: ${MODULES_TAR}\n"
else
    echo -e "[!] Warning: no *.ko modules found under ${OUT_DIR}/dist\n"
fi

#5. Package ramdiskless GKI boot.img (v4 header, 96 MiB Samsung boot partition footer)
MKBOOTIMG="${WDIR}/kernel_platform/tools/mkbootimg/mkbootimg.py"
AVBTOOL="${WDIR}/tools/avbtool"
if [ ! -f "$MKBOOTIMG" ]; then
    MKBOOTIMG=$(command -v mkbootimg || true)
fi
if [ ! -f "$AVBTOOL" ]; then
    AVBTOOL=$(command -v avbtool || true)
fi

if [ -n "$MKBOOTIMG" ] && [ -f "$MKBOOTIMG" ]; then
    echo -e "[+] Packaging ramdiskless GKI boot.img...\n"
    python3 "$MKBOOTIMG" \
        --header_version 4 \
        --kernel "${WDIR}/Image" \
        --pagesize 4096 \
        --os_version 13.0.0 \
        --os_patch_level 2025-08 \
        --output "${WDIR}/boot.img" || exit 1

    if [ -n "$AVBTOOL" ] && [ -f "$AVBTOOL" ]; then
        echo -e "[+] Adding AVB hash footer (partition_size: 100663296)...\n"
        python3 "$AVBTOOL" add_hash_footer \
            --image "${WDIR}/boot.img" \
            --partition_size 100663296 \
            --partition_name boot || exit 1
    else
        echo -e "[!] Warning: avbtool not found, boot.img has no AVB footer\n"
    fi
elif [ -f "${OUT_DIR}/dist/boot.img" ]; then
    cp "${OUT_DIR}/dist/boot.img" "${WDIR}/boot.img"
else
    echo -e "[-] Error: boot.img could not be built\n" >&2
    exit 1
fi

#6. Package universal AnyKernel3 flashable zip (split_boot + flash_boot)
if [ ! -d "${WDIR}/anykernel" ]; then
    echo -e "[-] Error: anykernel template directory missing\n" >&2
    exit 1
fi
if ! command -v zip >/dev/null 2>&1; then
    echo -e "[-] Error: zip command not found\n" >&2
    exit 1
fi

echo -e "[+] Building AnyKernel3 flashable zip...\n"
AK3_DIR="${WDIR}/out/anykernel_pkg"
AK3_ZIP="${WDIR}/AnyKernel3-M145F-A05S-${COMMIT_HASH}.zip"
rm -rf "$AK3_DIR" "$AK3_ZIP"
mkdir -p "$AK3_DIR"
cp -r "${WDIR}/anykernel/"* "$AK3_DIR/"
cp "${WDIR}/Image" "$AK3_DIR/Image"
(cd "$AK3_DIR" && zip -r9 "$AK3_ZIP" . -x "*.git*" "README.md" >/dev/null) || exit 1
rm -rf "$AK3_DIR"
echo -e "[+] Created: ${AK3_ZIP}\n"

echo -e "[+] Kernel build and packaging completed successfully\n"
exit 0
