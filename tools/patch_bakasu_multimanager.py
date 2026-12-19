#!/usr/bin/env python3
"""Patch BakaSU kernel tree for broad multi-manager compatibility.

Adds APK v2 certificates for SysNote, KernelSU-Next (standard + spoofed), SukiSU-Ultra/Nova,
and WildKSU, tolerates benign v3/v3.1/SourceStamp/DependencyInfo APK sig blocks,
and implements KSU_IOCTL_GET_HOOK_MODE (98) + KSU_IOCTL_GET_VERSION_TAG (99).
"""

import pathlib
import subprocess
import sys


def patch_file(path: pathlib.Path, replacements: list[tuple[str, str]]) -> None:
    text = path.read_text(encoding="utf-8")
    for old, new in replacements:
        if new in text:
            continue
        if old not in text:
            raise RuntimeError(f"Expected snippet not found in {path}:\n{old[:160]}")
        text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <KernelSU_dir>", file=sys.stderr)
        return 1

    ksu_dir = pathlib.Path(sys.argv[1]).resolve()

    # 1. Add additional manager certificates to manager_sign.h
    patch_file(
        ksu_dir / "kernel/manager/manager_sign.h",
        [
            (
                "// KOWX712/KernelSU\n"
                "#define EXPECTED_SIZE_KOWX712 0x375\n"
                '#define EXPECTED_HASH_KOWX712 "484fcba6e6c43b1fb09700633bf2fb4758f13cb0b2f4457b80d075084b26c588"\n',
                "// KOWX712/KernelSU\n"
                "#define EXPECTED_SIZE_KOWX712 0x375\n"
                '#define EXPECTED_HASH_KOWX712 "484fcba6e6c43b1fb09700633bf2fb4758f13cb0b2f4457b80d075084b26c588"\n\n'
                "// KernelSU-Next (standard & spoofed)\n"
                "#define EXPECTED_SIZE_NEXT 0x3e6\n"
                '#define EXPECTED_HASH_NEXT "79e590113c4c4c0c222978e413a5faa801666957b1212a328e46c00c69821bf7"\n\n'
                "// SukiSU-Ultra / SukiSU-Nova\n"
                "#define EXPECTED_SIZE_SUKISU 0x35c\n"
                '#define EXPECTED_HASH_SUKISU "947ae944f3de4ed4c21a7e4f7953ecf351bfa2b36239da37a34111ad29993eef"\n\n'
                "// WildKSU\n"
                "#define EXPECTED_SIZE_WILDKSU 0x381\n"
                '#define EXPECTED_HASH_WILDKSU "52d52d8c8bfbe53dc2b6ff1c613184e2c03013e090fe8905d8e3d5dc2658c2e4"\n\n'
                "// SysNote (com.sysnote.utility)\n"
                "#define EXPECTED_SIZE_SYSNOTE 0x370\n"
                '#define EXPECTED_HASH_SYSNOTE "a8d21cf7afc715132088df91207e45d304419ce85becf0bdf25002d11f6e20c9"\n',
            )
        ],
    )

    # 2. Register certificates in apk_sign_keys[] & allow benign extra APK sig block IDs
    patch_file(
        ksu_dir / "kernel/manager/apk_sign.c",
        [
            (
                "    { EXPECTED_SIZE_OFFICIAL, EXPECTED_HASH_OFFICIAL }, // tiann/KernelSU\n"
                "    { EXPECTED_SIZE_KOWX712, EXPECTED_HASH_KOWX712 }, // KOWX712/KernelSU\n",
                "    { EXPECTED_SIZE_OFFICIAL, EXPECTED_HASH_OFFICIAL }, // tiann/KernelSU\n"
                "    { EXPECTED_SIZE_KOWX712, EXPECTED_HASH_KOWX712 }, // KOWX712/KernelSU\n"
                "    { EXPECTED_SIZE_NEXT, EXPECTED_HASH_NEXT }, // KernelSU-Next\n"
                "    { EXPECTED_SIZE_SUKISU, EXPECTED_HASH_SUKISU }, // SukiSU-Ultra/Nova\n"
                "    { EXPECTED_SIZE_WILDKSU, EXPECTED_HASH_WILDKSU }, // WildKSU\n"
                "    { EXPECTED_SIZE_SYSNOTE, EXPECTED_HASH_SYSNOTE }, // SysNote\n",
            ),
            (
                "        } else if (id != 0x42726577u) { // APK verity padding\n",
                "        } else if (id != 0x42726577u && id != 0xf05368c0u && id != 0x1b93ad61u &&\n"
                "                   id != 0x6dff800du && id != 0x2b09189eu && id != 0x504b4453u) { // verity, v3, v3.1, SourceStamp, DependencyInfo\n",
            ),
        ],
    )

    # 3. Add GET_HOOK_MODE (98) and GET_VERSION_TAG (99) definitions to uapi/supercall.h
    patch_file(
        ksu_dir / "uapi/supercall.h",
        [
            (
                "// Downstream supercall struct\n",
                "struct ksu_get_hook_mode_cmd {\n"
                "    char mode[16];\n"
                "};\n\n"
                "struct ksu_get_version_tag_cmd {\n"
                "    char tag[32];\n"
                "};\n\n"
                "// Downstream supercall struct\n",
            ),
            (
                "// Downstream add IOCTL command definitions\n",
                "DEFINE_KSU_UAPI_CONST(__u32, KSU_IOCTL_GET_HOOK_MODE, _IOC(_IOC_READ, 'K', 98, 0))\n"
                "DEFINE_KSU_UAPI_CONST(__u32, KSU_IOCTL_GET_VERSION_TAG, _IOC(_IOC_READ, 'K', 99, 0))\n"
                "// Downstream add IOCTL command definitions\n",
            ),
        ],
    )

    # 4. Implement handlers in supercall/dispatch.c
    patch_file(
        ksu_dir / "kernel/supercall/dispatch.c",
        [
            (
                "// 100. GET_FULL_VERSION - Get full version string\n",
                "static int do_get_hook_mode(void __user *arg)\n"
                "{\n"
                "    struct ksu_get_hook_mode_cmd cmd = { 0 };\n"
                "#if defined(CONFIG_KSU_TRACEPOINT_HOOK)\n"
                '    const char *mode = "Tracepoint";\n'
                "#elif defined(CONFIG_KSU_MANUAL_HOOK)\n"
                '    const char *mode = "Manual";\n'
                "#else\n"
                '    const char *mode = "Inline";\n'
                "#endif\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 13, 0)\n"
                "    strscpy(cmd.mode, mode, sizeof(cmd.mode));\n"
                "#else\n"
                "    strlcpy(cmd.mode, mode, sizeof(cmd.mode));\n"
                "#endif\n"
                "    if (copy_to_user(arg, &cmd, sizeof(cmd)))\n"
                "        return -EFAULT;\n"
                "    return 0;\n"
                "}\n\n"
                "static int do_get_version_tag(void __user *arg)\n"
                "{\n"
                "    struct ksu_get_version_tag_cmd cmd = { 0 };\n"
                "#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 13, 0)\n"
                "    strscpy(cmd.tag, KSU_VERSION_FULL, sizeof(cmd.tag));\n"
                "#else\n"
                "    strlcpy(cmd.tag, KSU_VERSION_FULL, sizeof(cmd.tag));\n"
                "#endif\n"
                "    if (copy_to_user(arg, &cmd, sizeof(cmd)))\n"
                "        return -EFAULT;\n"
                "    return 0;\n"
                "}\n\n"
                "// 100. GET_FULL_VERSION - Get full version string\n",
            ),
            (
                "    // downstream begin\n",
                "    {\n"
                "        .cmd = KSU_IOCTL_GET_HOOK_MODE,\n"
                '        .name = "GET_HOOK_MODE",\n'
                "        .handler = do_get_hook_mode,\n"
                "        .perm_check = manager_or_root\n"
                "    },\n"
                "    {\n"
                "        .cmd = KSU_IOCTL_GET_VERSION_TAG,\n"
                '        .name = "GET_VERSION_TAG",\n'
                "        .handler = do_get_version_tag,\n"
                "        .perm_check = manager_or_root\n"
                "    },\n"
                "    // downstream begin\n",
            ),
        ],
    )

    # 5. Update Kbuild info line and commit locally so KSU_VERSION_FULL doesn't get '-dirty'
    patch_file(
        ksu_dir / "kernel/Kbuild",
        [
            (
                "$(info -- Supported Managers: KernelSU Official, KOWSU, BakaSU )",
                "$(info -- Supported Managers: SysNote, BakaSU/ReSukiSU, KernelSU Official, KOWSU, KernelSU-Next, SukiSU, WildKSU )",
            )
        ],
    )

    if (ksu_dir / ".git").exists():
        subprocess.run(["git", "-C", str(ksu_dir), "config", "user.name", "builder"], check=False)
        subprocess.run(["git", "-C", str(ksu_dir), "config", "user.email", "builder@local"], check=False)
        subprocess.run(["git", "-C", str(ksu_dir), "commit", "-am", "feat: expand multi-manager certs & compat ioctls"], check=False)

    print("[+] Patched BakaSU multi-manager support cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
