/*
 * USB serial link between the board and the host computer.
 *
 * The board shows up as a USB serial port. It sends packets:
 *
 *   offset  size  field
 *   0       4     magic "DGLK"
 *   4       1     type, one of the LINK_TYPE values below
 *   5       3     reserved, zero
 *   8       4     payload length, little endian
 *   12      n     payload
 *
 * Payloads (multi byte numbers are little endian):
 *   'I' image   width (2), height (2), bytes per pixel (1), zero (3), then the pixels.
 *               Bytes per pixel: 1 grey, 2 RGB565, 3 RGB888.
 *   'R' result  class index (2), class count (2), score as float (4),
 *               inference time in microseconds (4), frame number (4), then the class name.
 *   'N' info    text: "build=<id> w=<cols> h=<rows> c=<channels> labels=<a>,<b>,..."
 *   'E' error   text: the reason. Also the answer to 'n' when the firmware stopped on an error.
 *   'U', 'A'    firmware self-update, see self_update.c
 *
 * The host sends single byte commands:
 *   'n'  send the info packet
 *   'f'  send the camera frame exactly as the model sees it
 *   'p'  send the full camera frame, for a live preview
 *   'c'  send a colour photo for training, 160 x 120 RGB888
 *   'U'  start a firmware self-update
 *
 * The host side is in tools/link.py.
 */
#ifndef USB_LINK_H
#define USB_LINK_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define LINK_TYPE_IMAGE   'I'
#define LINK_TYPE_RESULT  'R'
#define LINK_TYPE_INFO    'N'
#define LINK_TYPE_UPDATE  'U'   /* self-update progress, see self_update.c */
#define LINK_TYPE_ACK     'A'
#define LINK_TYPE_ERROR   'E'

/* Start the USB device. Call once after the board is initialised. */
void LINK_Init(void);

/* Non zero while a host program has the serial port open. */
int LINK_HostListening(void);

/* Next command byte from the host, or -1 when there is none. */
int LINK_ReadByte(void);

/* Send one packet. head and body are sent back to back as the payload; either may be empty.
 * Returns 0 on success, -1 when the host stopped reading. */
int LINK_SendPacket(uint8_t type,
                    const uint8_t *head, uint32_t headLen,
                    const uint8_t *body, uint32_t bodyLen);

/* Handle the 'U' command: receive a new firmware image, check it, flash it and reset.
 * Returns only when the update was refused or failed; the old firmware then keeps running. */
void LINK_RunUpdate(void);

#ifdef __cplusplus
}
#endif

#endif /* USB_LINK_H */
