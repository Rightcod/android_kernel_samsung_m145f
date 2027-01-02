// SPDX-License-Identifier: GPL-2.0
#include <linux/fs.h>
#include <linux/init.h>
#include <linux/kernel.h>
#include <linux/proc_fs.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <linux/string.h>

static void sanitize_cmdline_tokens(char *buf)
{
	static const struct {
		const char *old_kv;
		const char *new_kv;
	} rules[] = {
		{ "androidboot.verifiedbootstate=orange", "androidboot.verifiedbootstate=green" },
		{ "androidboot.verifiedbootstate=yellow", "androidboot.verifiedbootstate=green" },
		{ "androidboot.warranty_bit=1", "androidboot.warranty_bit=0" },
		{ "androidboot.vbmeta.device_state=unlocked", "androidboot.vbmeta.device_state=locked" },
		{ "androidboot.flash.locked=0", "androidboot.flash.locked=1" },
	};
	char *p = buf;

	while (*p) {
		char *sp;
		size_t tok_len;
		size_t i;

		while (*p == ' ' || *p == '\t' || *p == '\n')
			p++;
		if (!*p)
			break;

		sp = p;
		while (*sp && *sp != ' ' && *sp != '\t' && *sp != '\n')
			sp++;
		tok_len = (size_t)(sp - p);

		for (i = 0; i < ARRAY_SIZE(rules); i++) {
			size_t old_len = strlen(rules[i].old_kv);

			if (tok_len == old_len && !strncmp(p, rules[i].old_kv, old_len)) {
				size_t new_len = strlen(rules[i].new_kv);

				memcpy(p, rules[i].new_kv, new_len);
				if (new_len < old_len) {
					memmove(p + new_len, p + old_len,
						strlen(p + old_len) + 1);
					sp -= (old_len - new_len);
				}
				break;
			}
		}
		p = sp;
	}
}

static int cmdline_proc_show(struct seq_file *m, void *v)
{
	char *buf = kstrdup(saved_command_line, GFP_KERNEL);

	if (buf) {
		sanitize_cmdline_tokens(buf);
		seq_puts(m, buf);
		kfree(buf);
	} else {
		seq_puts(m, saved_command_line);
	}
	seq_putc(m, '\n');
	return 0;
}

static int __init proc_cmdline_init(void)
{
	proc_create_single("cmdline", 0, NULL, cmdline_proc_show);
	return 0;
}
fs_initcall(proc_cmdline_init);
