/*
 * Firmware self-update over the USB serial link.
 *
 * The host sends a complete new firmware image. We keep it in RAM, check its CRC,
 * then a small routine that lives in RAM erases the application flash, writes the
 * new image and resets the chip. No buttons and no debugger needed.
 *
 * If an update ever leaves the board without a working application, the chip's
 * USB bootloader is untouched: hold User, tap Reset, release User, run ./board recover.
 *
 * The update is checked for length and CRC only. It is not signed: any program on the
 * computer that can open the serial port can send one. That fits a development board.
 * A product needs a signed update. The host tool refuses files that are not a firmware
 * (firmware_problem in tools/link.py).
 *
 * Protocol (the host side is in tools/link.py):
 *   host   'U' + length (4 bytes) + CRC32 (4 bytes), in one USB packet
 *   board  packet 'U', payload "ready" + chunk size (4 bytes)
 *   host   one chunk of image bytes        \  repeated until
 *   board  packet 'A', bytes received      /  all bytes arrived
 *   board  packet 'U', payload "flashing"  then it reprograms itself and resets
 *   board  packet 'E', payload = reason    on any error; the old firmware keeps running
 */
#include <string.h>
#include "NuMicro.h"
#include "vcom_serial.h"
#include "usb_link.h"

#define UPDATE_MAX_BYTES     (640u * 1024u)
#define RX_WAIT_LOOPS        60000000u      /* a few seconds without data ends the update */

/* The incoming image. It sits next to the tensor arena in SRAM0/1. */
__attribute__((section(".bss.sram.data"), aligned(32))) static uint8_t s_au8Image[UPDATE_MAX_BYTES];

static uint32_t Crc32(const uint8_t *p, uint32_t n)
{
    uint32_t crc = 0xFFFFFFFFu;

    while (n--)
    {
        crc ^= *p++;

        for (int k = 0; k < 8; k++)
        {
            crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
        }
    }

    return ~crc;
}

static void SendText(uint8_t type, const char *text)
{
    LINK_SendPacket(type, (const uint8_t *)text, strlen(text), NULL, 0);
}

/*
 * Runs from RAM, because it erases the flash that holds the rest of the program.
 * It must not call anything that lives in flash: register access and plain loops only.
 */
__attribute__((section(".ramfunc"), noinline, noreturn, optimize("O1", "no-tree-loop-distribute-patterns")))
static void RamProgramAndReset(const uint32_t *image, uint32_t words)
{
    uint32_t addr = FMC_APROM_BASE;

    for (uint32_t i = 0; i < words; i++, addr += 4)
    {
        if ((addr & (FMC_FLASH_PAGE_SIZE - 1)) == 0)
        {
            FMC->ISPCMD  = FMC_ISPCMD_PAGE_ERASE;
            FMC->ISPADDR = addr;
            FMC->ISPDAT  = 0;
            FMC->ISPTRG  = FMC_ISPTRG_ISPGO_Msk;
            __ISB();

            while (FMC->ISPTRG & FMC_ISPTRG_ISPGO_Msk)
            {
            }
        }

        FMC->ISPCMD  = FMC_ISPCMD_PROGRAM;
        FMC->ISPADDR = addr;
        FMC->ISPDAT  = image[i];
        FMC->ISPTRG  = FMC_ISPTRG_ISPGO_Msk;
        __ISB();

        while (FMC->ISPTRG & FMC_ISPTRG_ISPGO_Msk)
        {
        }
    }

    SYS->RSTCTL |= SYS_RSTCTL_CHIPRST_Msk;

    for (;;)
    {
    }
}

void LINK_RunUpdate(void)
{
    const uint32_t chunk = (HSUSBD->OPER & HSUSBD_OPER_CURSPD_Msk) ? EPB_MAX_PKT_SIZE : EPB_OTHER_MAX_PKT_SIZE;
    uint32_t length, expectedCrc;
    uint32_t received = 0;
    uint8_t arg[8];
    uint8_t ready[9] = { 'r', 'e', 'a', 'd', 'y', (uint8_t)chunk, (uint8_t)(chunk >> 8), 0, 0 };

    /* The length and the CRC32 follow the 'U' in the same packet. */
    for (uint32_t i = 0; i < sizeof(arg); i++)
    {
        const int b = LINK_ReadByte();

        if (b < 0)
        {
            SendText(LINK_TYPE_ERROR, "incomplete update command");
            return;
        }

        arg[i] = (uint8_t)b;
    }

    memcpy(&length, &arg[0], 4);
    memcpy(&expectedCrc, &arg[4], 4);

    if (length == 0 || length > UPDATE_MAX_BYTES || (length & 3u))
    {
        SendText(LINK_TYPE_ERROR, "bad length");
        return;
    }

    /* Start clean: drop whatever is left of the command packet. */
    gi8BulkOutReady = 0;
    gu32RxSize = 0;

    if (LINK_SendPacket(LINK_TYPE_UPDATE, ready, sizeof(ready), NULL, 0) < 0)
    {
        return;
    }

    while (received < length)
    {
        uint32_t wait = RX_WAIT_LOOPS;
        uint32_t n;
        uint8_t ack[4];

        while (!gi8BulkOutReady)
        {
            if (--wait == 0)
            {
                SendText(LINK_TYPE_ERROR, "timeout");
                return;
            }
        }

        n = gu32RxSize;

        if (n > length - received)
        {
            SendText(LINK_TYPE_ERROR, "too much data");
            return;
        }

        memcpy(&s_au8Image[received], gUsbRxBuf, n);
        received += n;
        gu32RxSize = 0;
        gi8BulkOutReady = 0;

        memcpy(ack, &received, 4);

        if (LINK_SendPacket(LINK_TYPE_ACK, ack, sizeof(ack), NULL, 0) < 0)
        {
            return;
        }
    }

    if (Crc32(s_au8Image, length) != expectedCrc)
    {
        SendText(LINK_TYPE_ERROR, "crc mismatch");
        return;
    }

    SendText(LINK_TYPE_UPDATE, "flashing");

    /* Give the last packet time to leave before USB goes quiet. */
    for (volatile uint32_t i = 0; i < 8000000u; i++)
    {
    }

    __disable_irq();
    SYS_UnlockReg();
    FMC_ENABLE_ISP();
    FMC_ENABLE_AP_UPDATE();

    RamProgramAndReset((const uint32_t *)s_au8Image, length / 4);
}
