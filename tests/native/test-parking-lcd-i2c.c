#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdarg.h>
#include <sys/ioctl.h>
#include <linux/gpio.h>
static int simulated_ioctl(int fd, unsigned long request, ...);
#define ioctl simulated_ioctl
#include "../../ngoai_vi/native/parking-lcd-i2c.c"
#undef ioctl

static unsigned state = SDA | SCL, starts, stops, bit_count, byte_count, value;
static int active;
static unsigned decoded[64];
static void edge(unsigned next) {
    if ((state & SCL) && (next & SCL) && ((state ^ next) & SDA)) {
        if (next & SDA) { ++stops; active = 0; }
        else { ++starts; active = 1; bit_count = 0; value = 0; }
    }
    if (active && !(state & SCL) && (next & SCL)) {
        if (bit_count % 9 < 8) {
            value = (value << 1) | ((next & SDA) ? 1U : 0U);
            if (bit_count % 9 == 7) {
                assert(byte_count < 64);
                decoded[byte_count++] = value;
                value = 0;
            }
        }
        ++bit_count;
    }
    state = next;
}
static int simulated_ioctl(int fd, unsigned long request, ...) {
    (void)fd;
    va_list args;
    va_start(args, request);
    void *ptr = va_arg(args, void *);
    va_end(args);
    if (request == GPIO_V2_LINE_SET_VALUES_IOCTL) {
        struct gpio_v2_line_values *v = ptr;
        /* Simulate a controller applying SDA before SCL. */
        edge((state & ~SDA) | ((unsigned)v->bits & SDA));
        edge((state & ~SCL) | ((unsigned)v->bits & SCL));
        return 0;
    }
    if (request == GPIO_V2_LINE_GET_VALUES_IOCTL) {
        struct gpio_v2_line_values *v = ptr;
        v->bits = state;
        if (active && bit_count && bit_count % 9 == 0) v->bits &= ~SDA;
        return 0;
    }
    errno = EINVAL;
    return -1;
}
int main(void) {
    const unsigned char data[] = {0x00, 0xff, 0xaa, 0x55, 0x80, 0x09};
    assert(lcd_i2c_write(99, 0x27, data, sizeof(data)) == 0);
    assert(starts == 1 && stops == 1);
    assert(byte_count == sizeof(data) + 1);
    assert(decoded[0] == 0x4e);
    for (unsigned i = 0; i < sizeof(data); ++i) assert(decoded[i+1] == data[i]);
    puts("NATIVE_I2C_PROTOCOL_TEST_PASSED");
    return 0;
}
