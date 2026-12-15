/*
 * tsukue selftest: a small program whose log a test tool can judge.
 *
 * It prints one line per test, "SELFTEST <name> PASS|FAIL <detail>", then
 * "SELFTEST done pass=N fail=M", and keeps a 1 kHz, 50 % PWM running on one pin
 * so that an oscilloscope has something to measure.
 */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>

#include "driver/gpio.h"
#include "driver/ledc.h"
#include "driver/pulse_cnt.h"
#include "esp_app_desc.h"
#include "esp_idf_version.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"

#define PWM_GPIO CONFIG_SELFTEST_PWM_GPIO
#define LOOP_GPIO CONFIG_SELFTEST_LOOP_GPIO
#define PWM_HZ 1000

static int s_pass;
static int s_fail;

static void report(const char *name, bool ok, const char *detail)
{
    printf("SELFTEST %s %s %s\n", name, ok ? "PASS" : "FAIL", detail);
    if (ok) {
        s_pass++;
    } else {
        s_fail++;
    }
}

/* Drive a pin high and low and read it back. */
static void test_gpio(void)
{
    char detail[48];
    const gpio_config_t io = {
        .pin_bit_mask = 1ULL << LOOP_GPIO,
        .mode = GPIO_MODE_INPUT_OUTPUT,
    };
    gpio_config(&io);
    gpio_set_level(LOOP_GPIO, 1);
    esp_rom_delay_us(50);
    int high = gpio_get_level(LOOP_GPIO);
    gpio_set_level(LOOP_GPIO, 0);
    esp_rom_delay_us(50);
    int low = gpio_get_level(LOOP_GPIO);
    gpio_set_direction(LOOP_GPIO, GPIO_MODE_DISABLE); /* stop driving the pin */
    bool ok = (high == 1) && (low == 0);
#if CONFIG_SELFTEST_FORCE_FAIL
    ok = false;
#endif
    snprintf(detail, sizeof(detail), "gpio=%d high=%d low=%d", LOOP_GPIO, high, low);
    report("gpio", ok, detail);
}

/* Start the PWM and count its own rising edges on the same pin. */
static void test_pwm(void)
{
    char detail[48];
    const ledc_timer_config_t timer = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .timer_num = LEDC_TIMER_0,
        .duty_resolution = LEDC_TIMER_10_BIT,
        .freq_hz = PWM_HZ,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&timer));
    const ledc_channel_config_t channel = {
        .gpio_num = PWM_GPIO,
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .channel = LEDC_CHANNEL_0,
        .timer_sel = LEDC_TIMER_0,
        .duty = 512, /* 50 % of 2^10 */
    };
    ESP_ERROR_CHECK(ledc_channel_config(&channel));

    const pcnt_unit_config_t unit_cfg = {
        .low_limit = -1,
        .high_limit = 30000,
    };
    pcnt_unit_handle_t unit = NULL;
    ESP_ERROR_CHECK(pcnt_new_unit(&unit_cfg, &unit));
    const pcnt_chan_config_t chan_cfg = {
        .edge_gpio_num = PWM_GPIO,
        .level_gpio_num = -1,
    };
    pcnt_channel_handle_t chan = NULL;
    ESP_ERROR_CHECK(pcnt_new_channel(unit, &chan_cfg, &chan));
    ESP_ERROR_CHECK(pcnt_channel_set_edge_action(chan, PCNT_CHANNEL_EDGE_ACTION_INCREASE,
                                                 PCNT_CHANNEL_EDGE_ACTION_HOLD));
    ESP_ERROR_CHECK(pcnt_unit_enable(unit));
    ESP_ERROR_CHECK(pcnt_unit_clear_count(unit));
    ESP_ERROR_CHECK(pcnt_unit_start(unit));

    int64_t t0 = esp_timer_get_time();
    vTaskDelay(pdMS_TO_TICKS(500));
    int count = 0;
    ESP_ERROR_CHECK(pcnt_unit_get_count(unit, &count));
    int64_t us = esp_timer_get_time() - t0;
    ESP_ERROR_CHECK(pcnt_unit_stop(unit));

    int hz = (int)((int64_t)count * 1000000 / us);
    bool ok = (hz >= PWM_HZ * 99 / 100) && (hz <= PWM_HZ * 101 / 100);
    snprintf(detail, sizeof(detail), "gpio=%d freq=%d", PWM_GPIO, hz);
    report("pwm", ok, detail);
}

void app_main(void)
{
    const esp_app_desc_t *app = esp_app_get_description();
    printf("\ntsukue-selftest %s (ESP-IDF %s)\n", app->version, esp_get_idf_version());

    test_gpio();
    test_pwm();
    printf("SELFTEST done pass=%d fail=%d\n", s_pass, s_fail);

#if CONFIG_SELFTEST_FORCE_PANIC
    abort();
#endif

    for (int tick = 1;; tick++) {
        vTaskDelay(pdMS_TO_TICKS(1000));
        printf("tick %d\n", tick);
    }
}
