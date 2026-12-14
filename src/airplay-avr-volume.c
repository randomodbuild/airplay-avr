/*
 * airplay-avr-volume: shairport-sync's run_this_when_volume_is_set hook.
 *
 * shairport-sync runs this, and waits for it, on every AirPlay volume change,
 * with the new volume as the argument: 0.0 (top of the phone's slider) down to
 * -30.0, or -144.0 for mute. The wake hook also runs it as
 * "airplay-avr-volume sync" once the receiver is on the Pi's input. The
 * argument goes to "airplay-avr daemon" over local UDP and this returns at
 * once; if the daemon isn't running, the message is simply dropped.
 *
 * It's C because shairport-sync waits for it: a shell script costs ~65 ms per
 * volume step on a Pi 1, this costs a few.
 */
#include <arpa/inet.h>
#include <netinet/in.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#ifndef VOLUME_PORT
#define VOLUME_PORT 50011
#endif

int main(int argc, char **argv) {
  if (argc < 2 || strlen(argv[1]) > 63)
    return 0;
  int s = socket(AF_INET, SOCK_DGRAM, 0);
  if (s < 0)
    return 0;
  struct sockaddr_in to;
  memset(&to, 0, sizeof to);
  to.sin_family = AF_INET;
  to.sin_port = htons(VOLUME_PORT);
  to.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  (void)sendto(s, argv[1], strlen(argv[1]), 0, (struct sockaddr *)&to, sizeof to);
  close(s);
  return 0;
}
