/*
 * USB serial link, built on Nuvoton's HSUSBD virtual COM port sample
 * (firmware/vendor/Device/VCOM). The packet format is described in usb_link.h.
 *
 * Receive is interrupt driven by the sample code. Transmit is polled here:
 * we wait for the bulk IN buffer to drain, then load the next packet.
 */
#include "NuMicro.h"
#include "vcom_serial.h"
#include "usb_link.h"

#define RX_BUF_SIZE        512
/* The vendor interrupt handler copies a whole endpoint buffer into gUsbRxBuf. */
_Static_assert(RX_BUF_SIZE >= EPB_BUF_LEN, "gUsbRxBuf must hold one full bulk OUT packet");
#define HS_PACKET_SIZE     EPA_MAX_PKT_SIZE         /* 512 at high speed */
#define FS_PACKET_SIZE     EPA_OTHER_MAX_PKT_SIZE   /* 64 at full speed  */
#define TX_WAIT_LOOPS      4000000u                 /* roughly a quarter second */

/* State shared with the sample's interrupt handler. */
uint8_t gUsbRxBuf[RX_BUF_SIZE] __attribute__((aligned(4)));
uint32_t gu32RxSize = 0;
uint32_t gu32TxSize = 0;
volatile int8_t gi8BulkOutReady = 0;
uint16_t gCtrlSignal = 0;            /* bit 0 DTR, bit 1 RTS, set by the host */
STR_VCOM_LINE_CODING g_LineCoding = {115200, 0, 0, 8};   /* reported to the host, otherwise unused */

extern S_HSUSBD_INFO_T gsHSInfo;

static uint32_t s_rxPos = 0;
static uint32_t s_pktFill = 0;   /* bytes loaded into the current bulk IN packet */
static volatile int s_txStalled = 0;

static void EnableUsbPhy(void)
{
    volatile int i;

    SYS->USBPHY &= ~SYS_USBPHY_HSUSBROLE_Msk;    /* device role */
    SYS->USBPHY = (SYS->USBPHY & ~(SYS_USBPHY_HSUSBROLE_Msk | SYS_USBPHY_HSUSBACT_Msk)) | SYS_USBPHY_HSOTGPHYEN_Msk;

    for (i = 0; i < 0x1000; i++)
    {
        __NOP();
    }

    SYS->USBPHY |= SYS_USBPHY_HSUSBACT_Msk;
    CLK_EnableModuleClock(HSUSBD0_MODULE);
}

void LINK_Init(void)
{
    SYS_UnlockReg();
    EnableUsbPhy();
    SYS_LockReg();

    HSUSBD_Open(&gsHSInfo, VCOM_ClassRequest, NULL);
    VCOM_Init();
    NVIC_EnableIRQ(HSUSBD_IRQn);
    HSUSBD_Start();
}

int LINK_HostListening(void)
{
    /* Bit 0 of the control signal is DTR. Serial libraries raise it when they open the port. */
    return ((gCtrlSignal & 0x1) != 0) && !s_txStalled;
}

int LINK_ReadByte(void)
{
    int c = -1;

    if (!gi8BulkOutReady)
    {
        return -1;
    }

    if (s_rxPos < gu32RxSize)
    {
        c = gUsbRxBuf[s_rxPos++];
    }

    if (s_rxPos >= gu32RxSize)
    {
        s_rxPos = 0;
        gu32RxSize = 0;
        gi8BulkOutReady = 0;
    }

    /* A fresh command means the host is reading again. */
    s_txStalled = 0;
    return c;
}

static int WaitTxEmpty(void)
{
    uint32_t n = TX_WAIT_LOOPS;

    while (!(HSUSBD->EP[EPA].EPINTSTS & HSUSBD_EPINTSTS_BUFEMPTYIF_Msk))
    {
        if (--n == 0)
        {
            /* Host is not reading. Drop what is queued and stop sending until it asks again. */
            HSUSBD->EP[EPA].EPRSPCTL = (HSUSBD->EP[EPA].EPRSPCTL & HSUSBD_EP_RSPCTL_HALT) | HSUSBD_EP_RSPCTL_FLUSH;
            s_pktFill = 0;
            s_txStalled = 1;
            return -1;
        }
    }

    return 0;
}

/* Streams bytes into bulk IN packets. Keeps a partly filled packet open across calls. */
static int StreamBytes(const uint8_t *buf, uint32_t len)
{
    const uint32_t pktSize = (HSUSBD->OPER & HSUSBD_OPER_CURSPD_Msk) ? HS_PACKET_SIZE : FS_PACKET_SIZE;

    while (len)
    {
        uint32_t room, n, i;

        if (s_pktFill == 0 && WaitTxEmpty() < 0)
        {
            return -1;
        }

        room = pktSize - s_pktFill;
        n = (len < room) ? len : room;

        for (i = 0; i < n; i++)
        {
            HSUSBD->EP[EPA].EPDAT_BYTE = buf[i];
        }

        buf += n;
        len -= n;
        s_pktFill += n;

        if (s_pktFill == pktSize)
        {
            /* The endpoint is in auto validate mode: a full packet is sent without further action. */
            s_pktFill = 0;
        }
    }

    return 0;
}

static int StreamEnd(void)
{
    if (s_pktFill != 0)
    {
        /* Short last packet: mark the packet end. Keep the halt bit as it is. */
        HSUSBD->EP[EPA].EPRSPCTL = (HSUSBD->EP[EPA].EPRSPCTL & HSUSBD_EP_RSPCTL_HALT) | HSUSBD_EP_RSPCTL_SHORTTXEN;
        s_pktFill = 0;
        return 0;
    }

    /* The data ended on a packet boundary. A zero length packet tells the host it is complete. */
    if (WaitTxEmpty() < 0)
    {
        return -1;
    }

    HSUSBD->EP[EPA].EPRSPCTL = HSUSBD_EP_RSPCTL_SHORTTXEN | HSUSBD_EP_RSPCTL_ZEROLEN;
    HSUSBD->EP[EPA].EPTXCNT = 0;
    return 0;
}

int LINK_SendPacket(uint8_t type,
                    const uint8_t *head, uint32_t headLen,
                    const uint8_t *body, uint32_t bodyLen)
{
    const uint32_t total = headLen + bodyLen;
    uint8_t hdr[12] =
    {
        'D', 'G', 'L', 'K', type, 0, 0, 0,
        (uint8_t)(total), (uint8_t)(total >> 8), (uint8_t)(total >> 16), (uint8_t)(total >> 24)
    };

    s_pktFill = 0;

    if (StreamBytes(hdr, sizeof(hdr)) < 0)
    {
        return -1;
    }

    if (headLen && StreamBytes(head, headLen) < 0)
    {
        return -1;
    }

    if (bodyLen && StreamBytes(body, bodyLen) < 0)
    {
        return -1;
    }

    return StreamEnd();
}
