subject: [RFC PATCH v1 0/3] virtio/vsock: fix credit update logic
author: Arseniy Krasnov <avkrasnov@sberdevices.ru>
date: Sat, 4 Mar 2023 00:57:48 +0300
message_id: c2d3e204-89d9-88e9-8a15-3fe027e56b4b@sberdevices.ru
in_reply_to: 
references: 
mailing_list: <kvm.vger.kernel.org>

Hello,

this patchset fixes two things in credit account logic:
1) Current implementation of 'virtio_transport_dec_rx_pkt()':

   value to update 'rx_bytes' and 'fwd_cnt' is calculated as:

   skb_headroom(skb) - sizeof(struct virtio_vsock_hdr) - skb->len;

   i'm a little bit confused about subtracting 'skb->len'. It is clear,
   that difference between first two components is number of bytes copied
   to user. 'skb_headroom()' is delta between 'data' and 'head'. 'data'
   is incremented on each copy data to user from skb by call 'skb_pull()'
   (at the same moment, 'skb->len' is decremented to the same amount of
   bytes). 'head' points to the header of the packet. But what is purpose
   of 'skb->len' here? For SOCK_STREAM is has no effect because this
   logic is called only when 'skb->len' == 0, but for SOCK_SEQPACKET and
   other future calls i think it is buggy.

2) For SOCK_SEQPACKET all sk_buffs are handled only once - after dequeue
   each sk_buff is removed, so user will never read rest of the data.
   Thus we need to update credit parameters of the socket ('rx_bytes' and
   'fwd_cnt') like whole sk_buff is read - so call 'skb_pull()' for the
   whole buffer.

Reproducer is included. To trigger problem run vsock_test without two
patches with fix - You will see 'Negative len:'. Patches with fixes
depends on reproducer due to 'pr_emerg()', but i can resend them, seems
not a big deal.


Arseniy Krasnov (3):
  test/vsock: SOCK_SEQPACKET 'rx_bytes'/'fwd_cnt' bug reproducer
  virtio/vsock: fix 'rx_bytes'/'fwd_cnt' calculation
  virtio/vsock: remove all data from sk_buff

 net/vmw_vsock/virtio_transport_common.c |  8 +++--
 tools/testing/vsock/vsock_test.c        | 44 +++++++++++++++++++++++++
 2 files changed, 50 insertions(+), 2 deletions(-)

-- 
2.25.1


---

subject: [RFC PATCH v1 1/3] test/vsock: SOCK_SEQPACKET 'rx_bytes'/'fwd_cnt'
 bug reproducer
author: Arseniy Krasnov <avkrasnov@sberdevices.ru>
date: Sat, 4 Mar 2023 01:00:13 +0300
message_id: 482863e2-217d-364f-2710-c1cbfd5db4e9@sberdevices.ru
in_reply_to: c2d3e204-89d9-88e9-8a15-3fe027e56b4b@sberdevices.ru
references: 
mailing_list: <kvm.vger.kernel.org>

virtio/vsock: replace virtio_vsock_pkt with sk_buff

Signed-off-by: Arseniy Krasnov <AVKrasnov@sberdevices.ru>

--- diffstat / below-cut notes ---
net/vmw_vsock/virtio_transport_common.c |  4 +++
 tools/testing/vsock/vsock_test.c        | 44 +++++++++++++++++++++++++
 2 files changed, 48 insertions(+)


---

subject: [RFC PATCH v1 2/3] virtio/vsock: fix 'rx_bytes'/'fwd_cnt' calculation
author: Arseniy Krasnov <avkrasnov@sberdevices.ru>
date: Sat, 4 Mar 2023 01:01:34 +0300
message_id: 0ec95196-7445-b183-022d-fd3e1e1a7529@sberdevices.ru
in_reply_to: c2d3e204-89d9-88e9-8a15-3fe027e56b4b@sberdevices.ru
references: 
mailing_list: <kvm.vger.kernel.org>

Substraction of 'skb->len' is redundant here: 'skb_headroom()' is delta
between 'data' and 'head' pointers, e.g. it is number of bytes returned
to user (of course accounting size of header). 'skb->len' is number of
bytes rest in buffer.

Fixes: 71dc9ec9ac7d ("virtio/vsock: replace virtio_vsock_pkt with sk_buff")
Signed-off-by: Arseniy Krasnov <AVKrasnov@sberdevices.ru>

--- diffstat / below-cut notes ---
net/vmw_vsock/virtio_transport_common.c | 2 +-
 1 file changed, 1 insertion(+), 1 deletion(-)


---

subject: [RFC PATCH v1 3/3] virtio/vsock: remove all data from sk_buff
author: Arseniy Krasnov <avkrasnov@sberdevices.ru>
date: Sat, 4 Mar 2023 01:02:29 +0300
message_id: b6fe000f-5638-28d0-525f-ce38cc2cb036@sberdevices.ru
in_reply_to: c2d3e204-89d9-88e9-8a15-3fe027e56b4b@sberdevices.ru
references: 
mailing_list: <kvm.vger.kernel.org>

In case of SOCK_SEQPACKET all sk_buffs are used once - after read some
data from it, it will be removed, so user will never read rest of the
data. Thus we need to update credit parameters of the socket like whole
sk_buff is read - so call 'skb_pull()' for the whole buffer.

Fixes: 71dc9ec9ac7d ("virtio/vsock: replace virtio_vsock_pkt with sk_buff")
Signed-off-by: Arseniy Krasnov <AVKrasnov@sberdevices.ru>

--- diffstat / below-cut notes ---
net/vmw_vsock/virtio_transport_common.c | 2 +-
 1 file changed, 1 insertion(+), 1 deletion(-)
