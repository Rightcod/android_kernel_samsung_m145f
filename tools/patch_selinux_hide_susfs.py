#!/usr/bin/env python3
"""Extend BakaSU selinux_hide_susfs.c with CONFIG_KSU_SELINUX_HIDE_EXPAND guards.

In SUSFS-enabled kernels, BakaSU compiles selinux_hide_susfs.c instead of
selinux_hide_auto.c. This script mirrors the SEL_ACCESS and SEL_CONTEXT
blocked-context guards from selinux_hide_expand.sh into selinux_hide_susfs.c
so CONFIG_KSU_SELINUX_HIDE_EXPAND=y actually takes effect with SUSFS.
"""

import pathlib
import sys


MARKER = "/* KSU_SELINUX_HIDE_EXPAND_SUSFS */"
AUTO_MARKER = "/* KSU_SELINUX_HIDE_AUTO_ENABLE */"

AUTO_OLD_MUTEX = "static DEFINE_MUTEX(selinux_hide_mutex);"
AUTO_NEW_MUTEX = (
    "static DEFINE_MUTEX(selinux_hide_mutex);\n"
    "static bool ksu_selinux_hide_user_set __read_mostly = false;"
)
AUTO_OLD_SET = (
    "    mutex_lock(&selinux_hide_mutex);\n"
    "    ksu_selinux_hide_enabled = enable;"
)
AUTO_NEW_SET = (
    "    mutex_lock(&selinux_hide_mutex);\n"
    "    ksu_selinux_hide_user_set = true;\n"
    "    ksu_selinux_hide_enabled = enable;"
)
AUTO_OLD_PFD = (
    "    if (!fake_status) {\n"
    '        pr_err("selinux_hide: fake status is not initialized after post-fs-data!\\n");\n'
    "    }\n"
    "}"
)
AUTO_NEW_PFD = (
    "    if (!fake_status) {\n"
    '        pr_err("selinux_hide: fake status is not initialized after post-fs-data!\\n");\n'
    "    }\n"
    "    /* KSU_SELINUX_HIDE_AUTO_ENABLE */\n"
    "    mutex_lock(&selinux_hide_mutex);\n"
    "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0) || defined(KSU_COMPAT_HAS_SELINUX_POLICY_STRUCT)\n"
    "    if (!ksu_selinux_hide_user_set && !ksu_selinux_hide_running && backup_sepolicy) {\n"
    "        if (!ksu_selinux_hide_enable()) {\n"
    "            ksu_selinux_hide_enabled = true;\n"
    "            ksu_selinux_hide_running = true;\n"
    '            pr_info("selinux_hide: auto-enabled at post-fs-data\\n");\n'
    "        }\n"
    "    }\n"
    "#endif\n"
    "    mutex_unlock(&selinux_hide_mutex);\n"
    "}"
)

HELPERS = """#include <linux/rcupdate.h>
#include <linux/slab.h>
#include <linux/string.h>

/* KSU_SELINUX_HIDE_EXPAND_SUSFS */
#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0) || defined(KSU_COMPAT_HAS_SELINUX_POLICY_STRUCT)
extern void susfs_register_backup_sepolicy(struct selinux_policy *policy);
#endif

#ifdef CONFIG_KSU_SELINUX_HIDE_EXPAND
static const char *const ksu_selinux_hide_blocked_contexts[] = {
    "u:r:ksu:s0",
    "u:object_r:ksu_file:s0",
    "u:r:magisk:s0",
    "u:object_r:magisk_file:s0",
    "u:object_r:lsposed_file:s0",
    "u:r:droidspacesd:s0",
    "u:r:msd_app:s0",
    "u:r:msd_daemon:s0",
    "u:object_r:xposed_data:s0",
    "u:r:adbroot:s0",
    "u:object_r:xposed_file:s0",
    "u:object_r:zygisk_file:s0",
    "u:object_r:yukizygisk_file:s0",
    "u:r:kp:s0",
};

// Types that LineageOS and the ROMs based on it add to the policy, for example
// u:object_r:lineage_hardware_service:s0.  No stock policy contains them.
static const char *const ksu_selinux_hide_rom_types[] = {
    "lineage",
    "livedisplay",
    "adbroot",
    ":custom_version_prop:",
};

static bool ksu_selinux_hide_names_rom(const char *text, size_t size)
{
    size_t i;

    for (i = 0; i < sizeof(ksu_selinux_hide_rom_types) / sizeof(ksu_selinux_hide_rom_types[0]); i++) {
        if (strnstr(text, ksu_selinux_hide_rom_types[i], size))
            return true;
    }
    return false;
}

static bool ksu_selinux_hide_blocked_context_text(const char *text, size_t size)
{
    size_t i;

    if (!text || !size)
        return false;

    for (i = 0; i < sizeof(ksu_selinux_hide_blocked_contexts) / sizeof(ksu_selinux_hide_blocked_contexts[0]); i++) {
        if (strnstr(text, ksu_selinux_hide_blocked_contexts[i], size))
            return true;
    }
    return ksu_selinux_hide_names_rom(text, size);
}
#endif /* CONFIG_KSU_SELINUX_HIDE_EXPAND */
"""

OLD_VARS = """static write_op_fn *access_write;
static write_op_fn orig_access_write;"""

NEW_VARS = """static write_op_fn *access_write;
static write_op_fn orig_access_write;
#ifdef CONFIG_KSU_SELINUX_HIDE_EXPAND
static write_op_fn *context_write;
static write_op_fn orig_context_write;
#endif"""

NEW_ACCESS_HEAD = """static ssize_t my_write_access(struct file *file, char *buf, size_t size)
{
    ssize_t len;
    char *seqno;
    char *end, *seqno_end;
    int i;
#ifdef CONFIG_KSU_SELINUX_HIDE_EXPAND
    bool is_hidden_app = buf && size && current_uid().val >= 10000 && ksu_selinux_hide_running;
    char stack_query[256];
    char *heap_query = NULL;
    const char *query = NULL;
    size_t query_len = 0;

    if (is_hidden_app) {
        if (size < sizeof(stack_query)) {
            memcpy(stack_query, buf, size);
            stack_query[size] = '\\0';
            query = stack_query;
            query_len = size;
        } else {
            size_t cap = size < SIMPLE_TRANSACTION_LIMIT ? size : (SIMPLE_TRANSACTION_LIMIT - 1);

            heap_query = kmalloc(cap + 1, GFP_KERNEL);
            if (heap_query) {
                memcpy(heap_query, buf, cap);
                heap_query[cap] = '\\0';
                query = heap_query;
                query_len = cap;
            }
        }
    }
#endif

    len = orig_access_write(file, buf, size);
    seqno = buf;"""

OLD_ACCESS_HEAD = """static ssize_t my_write_access(struct file *file, char *buf, size_t size)
{
    ssize_t len = orig_access_write(file, buf, size);
    char *seqno = buf;
    char *end, *seqno_end;
    int i;"""

OLD_ACCESS_GATE = """    if (len <= 0 || len >= SIMPLE_TRANSACTION_LIMIT || current_uid().val < 10000 || !ksu_selinux_hide_running)
        return len;"""

NEW_ACCESS_GATE = """    if (len <= 0 || len >= SIMPLE_TRANSACTION_LIMIT || current_uid().val < 10000 || !ksu_selinux_hide_running) {
#ifdef CONFIG_KSU_SELINUX_HIDE_EXPAND
        kfree(heap_query);
#endif
        return len;
    }

#ifdef CONFIG_KSU_SELINUX_HIDE_EXPAND
    /* Post-lookup only: keep invalid and hidden KSU context parse latencies symmetric. */
    if (query &&
        ((strnstr(query, "u:r:shell:s0", query_len) && strnstr(query, "u:r:su:s0", query_len)) ||
         strnstr(query, "u:r:fsck_untrusted:s0", query_len) ||
         ksu_selinux_hide_blocked_context_text(query, query_len))) {
        kfree(heap_query);
        memset(buf, 0, len);
        return -EINVAL;
    }
    kfree(heap_query);
#endif"""

CONTEXT_FN = """
#ifdef CONFIG_KSU_SELINUX_HIDE_EXPAND
static ssize_t my_write_context(struct file *file, char *buf, size_t size)
{
    ssize_t len = orig_context_write(file, buf, size);

    /* Post-lookup only: hidden KSU/module types fail backup policy lookup with -EINVAL timing parity. */
    if (len > 0 && current_uid().val >= 10000 && ksu_selinux_hide_running &&
        ksu_selinux_hide_blocked_context_text(buf, (size_t)len)) {
        memset(buf, 0, len);
        return -EINVAL;
    }
    return len;
}
#endif
"""

OLD_HOOK_RET = """    if (ret) {
        pr_err("selinux_hide: init: patch_text access_write err: %d\\n", ret);
        access_write = NULL;
        return ret;
    }

    return 0;"""

NEW_HOOK_RET = """    if (ret) {
        pr_err("selinux_hide: init: patch_text access_write err: %d\\n", ret);
        access_write = NULL;
        return ret;
    }

#ifdef CONFIG_KSU_SELINUX_HIDE_EXPAND
    if (!context_write) {
        context_write = &selinux_write_op[SEL_CONTEXT];
        pr_info("selinux_hide: context_write: 0x%lx [%pSb]\\n", (unsigned long)*context_write, *context_write);
        write_op_fn my_ctx = my_write_context;
        orig_context_write = *context_write;
        ret = ksu_patch_text(context_write, &my_ctx, sizeof(my_ctx), KSU_PATCH_TEXT_FLUSH_DCACHE);
        if (ret) {
            pr_err("selinux_hide: init: patch_text context_write err: %d\\n", ret);
            context_write = NULL;
            return ret;
        }
    }
#endif

#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0) || defined(KSU_COMPAT_HAS_SELINUX_POLICY_STRUCT)
    susfs_register_backup_sepolicy(backup_sepolicy);
#endif

    return 0;"""

OLD_UNHOOK_HEAD = """static void ksu_selinux_hide_unhook(void)
{
    int ret;

    if (!access_write)
        return;"""

NEW_UNHOOK_HEAD = """static void ksu_selinux_hide_unhook(void)
{
    int ret;

#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0) || defined(KSU_COMPAT_HAS_SELINUX_POLICY_STRUCT)
    susfs_register_backup_sepolicy(NULL);
#endif

#ifdef CONFIG_KSU_SELINUX_HIDE_EXPAND
    if (context_write) {
        ret = ksu_patch_text(context_write, &orig_context_write, sizeof(orig_context_write),
                             KSU_PATCH_TEXT_FLUSH_DCACHE);
        if (ret) {
            pr_err("selinux_hide: exit: patch_text context_write err: %d\\n", ret);
        } else {
            context_write = NULL;
        }
    }
#endif

    if (!access_write)
        return;"""


def main() -> int:
    check_only = False
    args = [a for a in sys.argv[1:]]
    if "--check" in args:
        check_only = True
        args.remove("--check")
    if len(args) != 1:
        print(f"Usage: {sys.argv[0]} [--check] <KernelSU_dir>", file=sys.stderr)
        return 2

    target = pathlib.Path(args[0]).resolve() / "kernel/feature/selinux_hide/selinux_hide_susfs.c"
    core = pathlib.Path(args[0]).resolve() / "kernel/feature/selinux_hide/selinux_hide.c"
    if not target.is_file():
        print(f"error: {target} not found", file=sys.stderr)
        return 1
    if not core.is_file():
        print(f"error: {core} not found", file=sys.stderr)
        return 1

    text = target.read_text(encoding="utf-8")
    core_text = core.read_text(encoding="utf-8")
    susfs_patched = MARKER in text
    core_patched = AUTO_MARKER in core_text

    if susfs_patched:
        required = (
            "susfs_register_backup_sepolicy",
            "ksu_selinux_hide_names_rom",
            "ksu_selinux_hide_blocked_context_text",
            "my_write_context",
            "selinux_write_op[SEL_CONTEXT]",
            "context_write = NULL;",
            "Post-lookup only",
        )
        missing = [r for r in required if r not in text]
        if missing:
            print(f"error: {target} partially patched, missing: {missing}", file=sys.stderr)
            return 1
    if core_patched:
        core_required = (
            "ksu_selinux_hide_user_set",
            "auto-enabled at post-fs-data",
        )
        core_missing = [r for r in core_required if r not in core_text]
        if core_missing:
            print(f"error: {core} partially patched, missing: {core_missing}", file=sys.stderr)
            return 1

    if susfs_patched and core_patched:
        print(f"check {target} & {core}: already applied")
        return 0

    if check_only:
        print(f"check {target} ({susfs_patched}) & {core} ({core_patched}): not fully applied")
        return 1

    if not susfs_patched:
        for label, old in (
            ("include anchor", '#include "hook/patch_memory.h"\n'),
            ("vars", OLD_VARS),
            ("my_write_access head", OLD_ACCESS_HEAD),
            ("my_write_access gate", OLD_ACCESS_GATE),
            ("hook return", OLD_HOOK_RET),
            ("unhook head", OLD_UNHOOK_HEAD),
        ):
            if text.count(old) != 1:
                print(f"error: expected exactly 1 match for {label} in {target}", file=sys.stderr)
                return 1

        text = text.replace('#include "hook/patch_memory.h"\n', '#include "hook/patch_memory.h"\n\n' + HELPERS, 1)
        text = text.replace(OLD_VARS, NEW_VARS, 1)
        text = text.replace(OLD_ACCESS_HEAD, NEW_ACCESS_HEAD, 1)
        text = text.replace(OLD_ACCESS_GATE, NEW_ACCESS_GATE, 1)
        # Place my_write_context right before ksu_selinux_hide_prepare
        prep_anchor = "static void ksu_selinux_hide_prepare(void)"
        if text.count(prep_anchor) != 1:
            print(f"error: expected 1 match for prepare anchor in {target}", file=sys.stderr)
            return 1
        text = text.replace(prep_anchor, CONTEXT_FN + "\n" + prep_anchor, 1)
        text = text.replace(OLD_HOOK_RET, NEW_HOOK_RET, 1)
        text = text.replace(OLD_UNHOOK_HEAD, NEW_UNHOOK_HEAD, 1)
        target.write_text(text, encoding="utf-8")
        print(f"patched {target}")

    if not core_patched:
        for label, old in (
            ("mutex anchor", AUTO_OLD_MUTEX),
            ("feature_set anchor", AUTO_OLD_SET),
            ("post_fs_data anchor", AUTO_OLD_PFD),
        ):
            if core_text.count(old) != 1:
                print(f"error: expected exactly 1 match for {label} in {core}", file=sys.stderr)
                return 1
        core_text = core_text.replace(AUTO_OLD_MUTEX, AUTO_NEW_MUTEX, 1)
        core_text = core_text.replace(AUTO_OLD_SET, AUTO_NEW_SET, 1)
        core_text = core_text.replace(AUTO_OLD_PFD, AUTO_NEW_PFD, 1)
        core.write_text(core_text, encoding="utf-8")
        print(f"patched {core}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
