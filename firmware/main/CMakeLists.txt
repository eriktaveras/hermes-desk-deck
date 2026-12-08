file(GLOB FONT_SOURCES "fonts/*.c")
file(GLOB ICON_SOURCES "icons/*.c")
idf_component_register(SRCS "main.c" "board.c" "ui.c" ${FONT_SOURCES} ${ICON_SOURCES} INCLUDE_DIRS "." REQUIRES esp_lcd esp_driver_i2c esp_driver_gpio esp_driver_uart esp_timer json nvs_flash mbedtls esp_app_format)
