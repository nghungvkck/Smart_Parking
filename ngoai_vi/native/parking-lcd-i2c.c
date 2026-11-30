/* Fast open-drain I2C on BCM20/SCL and BCM16/SDA.
 * Uses Linux GPIO v2 line requests; no kernel overlay or root service.
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include <linux/gpio.h>
#include "parking-config.h"

#define SDA 1U
#define SCL 2U
/* Dùng CLOCK_MONOTONIC để mốc timeout không bị nhảy theo giờ hệ thống. */
static uint64_t clock_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ULL + (uint64_t)t.tv_nsec;
}
/* Busy-wait ngắn cho cạnh I2C; nanosleep trên Linux có thể trễ quá chu kỳ bus. */
static void half_cycle(void) {
    uint64_t until = clock_ns() + LCD_HALF_CYCLE_NS;
    while (clock_ns() < until) {}
}
/* OPEN_DRAIN: giá trị 1 nhả line cho điện trở kéo lên, không chủ động cấp 5 V. */
static int drive(int fd, uint64_t values) {
    struct gpio_v2_line_values v = {.bits = values, .mask = SDA | SCL};
    return ioctl(fd, GPIO_V2_LINE_SET_VALUES_IOCTL, &v);
}
/* Đọc cả hai line trong cùng ioctl để quan sát mức SCL/SDA nhất quán. */
static int levels(int fd, uint64_t *bits) {
    struct gpio_v2_line_values v = {.mask = SDA | SCL};
    if (ioctl(fd, GPIO_V2_LINE_GET_VALUES_IOCTL, &v) < 0) return -1;
    *bits = v.bits;
    return 0;
}
/* Nhả SCL và đợi slave hết clock stretching; timeout ngăn bus bị treo vô hạn. */
static int clock_high(int fd, uint64_t data) {
    if (drive(fd, data | SCL) < 0) return -1;
    uint64_t deadline = clock_ns() + LCD_CLOCK_STRETCH_NS, bits;
    do {
        if (levels(fd, &bits) < 0) return -1;
        if (bits & SCL) { half_cycle(); return 0; }
    } while (clock_ns() < deadline);
    errno = ETIMEDOUT;
    return -1;
}
/* STOP phải kéo SDA từ thấp lên cao trong lúc SCL đang cao. */
static int stop_bus(int fd) {
    if (drive(fd, 0) < 0) return -1;
    half_cycle();
    if (clock_high(fd, 0) < 0) return -1;
    if (drive(fd, SDA | SCL) < 0) return -1;
    half_cycle();
    return 0;
}
/* Gửi MSB trước rồi đọc ACK thứ chín; thay SDA chỉ trong pha SCL thấp. */
static int send_byte(int fd, unsigned value) {
    uint64_t previous = 0;
    for (int i = 7; i >= 0; --i) {
        /* Lower SCL before changing SDA: multi-line writes need not be atomic. */
        if (drive(fd, previous) < 0) return -1;
        uint64_t data = (value & (1U << i)) ? SDA : 0;
        if (drive(fd, data) < 0) return -1;
        half_cycle();
        if (clock_high(fd, data) < 0) return -1;
        previous = data;
    }
    /* Lower clock before releasing SDA for the slave's ACK. */
    if (drive(fd, (value & 1U) ? SDA : 0) < 0) return -1;
    if (drive(fd, SDA) < 0) return -1;
    half_cycle();
    if (clock_high(fd, SDA) < 0) return -1;
    uint64_t bits;
    if (levels(fd, &bits) < 0) return -1;
    if (drive(fd, SDA) < 0) return -1;
    if (bits & SDA) { errno = ENXIO; return -1; }
    return 0;
}
/* Handle trả về sở hữu cả hai GPIO; đóng chip fd không làm mất line request. */
int lcd_i2c_open(void) {
    int chip = open(LCD_GPIO_CHIP, O_RDONLY | O_CLOEXEC);
    if (chip < 0) return -1;
    struct gpio_v2_line_request req;
    memset(&req, 0, sizeof(req));
    req.offsets[0] = LCD_SDA_BCM;
    req.offsets[1] = LCD_SCL_BCM;
    req.num_lines = 2;
    snprintf(req.consumer, sizeof(req.consumer), "parking-lcd-i2c");
    req.config.flags = GPIO_V2_LINE_FLAG_OUTPUT | GPIO_V2_LINE_FLAG_OPEN_DRAIN;
    req.config.num_attrs = 1;
    req.config.attrs[0].attr.id = GPIO_V2_LINE_ATTR_ID_OUTPUT_VALUES;
    req.config.attrs[0].attr.values = SDA | SCL;
    req.config.attrs[0].mask = SDA | SCL;
    int rc = ioctl(chip, GPIO_V2_GET_LINE_IOCTL, &req);
    int saved = errno;
    close(chip);
    errno = saved;
    return rc < 0 ? -1 : req.fd;
}
/* Phát START/address/data/STOP; giữ errno lỗi gốc nếu việc dọn bus cũng lỗi. */
int lcd_i2c_write(int fd, unsigned address, const unsigned char *data, size_t length) {
    if (address > 0x7f || (length && !data)) { errno = EINVAL; return -1; }
    uint64_t bits;
    if (clock_high(fd, SDA) < 0) return -1;
    if (levels(fd, &bits) < 0) return -1;
    if (!(bits & SDA)) { errno = EBUSY; return -1; }
    /* START: falling SDA while SCL is high. */
    if (drive(fd, SCL) < 0) return -1;
    half_cycle();
    int rc = send_byte(fd, address << 1);
    for (size_t i = 0; rc == 0 && i < length; ++i) rc = send_byte(fd, data[i]);
    int saved = errno;
    if (stop_bus(fd) < 0 && rc == 0) return -1;
    if (rc < 0) errno = saved;
    return rc;
}
/* Đóng line-request fd để kernel trả GPIO về trạng thái không bị chiếm. */
int lcd_i2c_close(int fd) { return close(fd); }
