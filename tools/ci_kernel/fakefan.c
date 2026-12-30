// SPDX-License-Identifier: MIT
/* A motherboard fan chip and a CPU sensor that do not exist, for tools/ci_fan.sh on a throw-away machine.
 * The chip looks like an nct6798 behind the driver nct6775: pwm1, pwm1_enable (5: BIOS, 1: manual), fan1_input.
 * /sys/module/fakefan/parameters/cpu_temp sets the CPU temperature in millidegrees. */
#include <linux/device.h>
#include <linux/err.h>
#include <linux/hwmon.h>
#include <linux/hwmon-sysfs.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/platform_device.h>

static int cpu_temp = 45000;
module_param(cpu_temp, int, 0644);
static char *cpu_name = "k10temp";
module_param(cpu_name, charp, 0444);
static char *cpu_label = "Tctl";
module_param(cpu_label, charp, 0444);

static int pwm = 100, enable = 5;

static ssize_t pwm1_show(struct device *d, struct device_attribute *a, char *buf)
{
	return sprintf(buf, "%d\n", pwm);
}
static ssize_t pwm1_store(struct device *d, struct device_attribute *a, const char *buf, size_t n)
{
	int wert, fehler = kstrtoint(buf, 10, &wert);

	if (fehler)
		return fehler;
	if (wert < 0 || wert > 255)
		return -EINVAL;
	pwm = wert;
	return n;
}
static ssize_t pwm1_enable_show(struct device *d, struct device_attribute *a, char *buf)
{
	return sprintf(buf, "%d\n", enable);
}
static ssize_t pwm1_enable_store(struct device *d, struct device_attribute *a, const char *buf, size_t n)
{
	int wert, fehler = kstrtoint(buf, 10, &wert);

	if (fehler)
		return fehler;
	if (wert < 0 || wert > 5)
		return -EINVAL;
	enable = wert;
	if (enable == 5)
		pwm = 100;		/* the BIOS decides again */
	else if (enable == 0)
		pwm = 255;
	return n;
}
static ssize_t fan1_input_show(struct device *d, struct device_attribute *a, char *buf)
{
	return sprintf(buf, "%d\n", pwm * 1500 / 255);
}
static DEVICE_ATTR_RW(pwm1);
static DEVICE_ATTR_RW(pwm1_enable);
static DEVICE_ATTR_RO(fan1_input);
static struct attribute *fan_attrs[] = {
	&dev_attr_pwm1.attr, &dev_attr_pwm1_enable.attr, &dev_attr_fan1_input.attr, NULL
};
ATTRIBUTE_GROUPS(fan);

static ssize_t temp1_input_show(struct device *d, struct device_attribute *a, char *buf)
{
	return sprintf(buf, "%d\n", cpu_temp);
}
static ssize_t temp1_label_show(struct device *d, struct device_attribute *a, char *buf)
{
	return sprintf(buf, "%s\n", cpu_label);
}
static DEVICE_ATTR_RO(temp1_input);
static DEVICE_ATTR_RO(temp1_label);
static struct attribute *cpu_attrs[] = { &dev_attr_temp1_input.attr, &dev_attr_temp1_label.attr, NULL };
ATTRIBUTE_GROUPS(cpu);

static int fan_probe(struct platform_device *p)
{
	return PTR_ERR_OR_ZERO(devm_hwmon_device_register_with_groups(&p->dev, "nct6798", NULL, fan_groups));
}
static int cpu_probe(struct platform_device *p)
{
	return PTR_ERR_OR_ZERO(devm_hwmon_device_register_with_groups(&p->dev, cpu_name, NULL, cpu_groups));
}
static struct platform_driver fan_driver = { .probe = fan_probe, .driver = { .name = "nct6775" } };
static struct platform_driver cpu_driver = { .probe = cpu_probe, .driver = { .name = "fakecputemp" } };
static struct platform_device *fan_device, *cpu_device;

static int __init fakefan_init(void)
{
	int fehler = platform_driver_register(&fan_driver);

	if (fehler)
		return fehler;
	fehler = platform_driver_register(&cpu_driver);
	if (fehler) {
		platform_driver_unregister(&fan_driver);
		return fehler;
	}
	fan_device = platform_device_register_simple("nct6775", 656, NULL, 0);
	cpu_device = platform_device_register_simple("fakecputemp", 0, NULL, 0);
	return 0;
}
static void __exit fakefan_exit(void)
{
	if (!IS_ERR(cpu_device))
		platform_device_unregister(cpu_device);
	if (!IS_ERR(fan_device))
		platform_device_unregister(fan_device);
	platform_driver_unregister(&cpu_driver);
	platform_driver_unregister(&fan_driver);
}
module_init(fakefan_init);
module_exit(fakefan_exit);
MODULE_LICENSE("Dual MIT/GPL");
MODULE_DESCRIPTION("A fan chip and a CPU sensor that do not exist, for tests");
