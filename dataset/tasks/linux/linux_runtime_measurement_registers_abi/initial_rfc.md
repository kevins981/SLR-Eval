subject: [RFC PATCH v1 0/4] tsm: Runtime measurement registers ABI
author: Samuel Ortiz <sameo@rivosinc.com>
date: Sun, 14 Jan 2024 23:35:26 +0100
message_id: 20240114223532.290550-1-sameo@rivosinc.com
in_reply_to: 
references: 
mailing_list: <linux-coco.lists.linux.dev>

Some confidential computing architectures (Intel TDX, ARM CCA, RISC-V
CoVE) provide their guests with a set of measurements registers that can
be extended at runtime, i.e. after the initial, host-initiated
measurements of the TVM are finalized. Those runtime measurement
registers (RTMR) are isolated from the host accessible ones but TSMs
include them in their signed attestation reports.

All architectures supporting RTMRs expose a similar interface to their
TVMs: An extension command/call that takes a measurement value and an
RTMR index to extend it with, and a readback command for reading an RTMR
value back (taking an RTMR index as an argument as well). This patch series
builds an architecture agnostic, configfs-based ABI for userspace to extend
and read RTMR values back. It extends the current TSM ops structure and
each confidential computing architecture can implement this extension to
provide RTMR support.

--- diffstat / below-cut notes ---
Samuel Ortiz (4):
  tsm: Runtime measurement register support
  tsm: Add RTMRs to the configfs-tsm hierarchy
  tsm: Allow for mapping RTMRs to TCG TPM PCRs
  tsm: Allow for extending and reading configured RTMRs

 drivers/virt/coco/Kconfig |   1 +
 drivers/virt/coco/tsm.c   | 362 ++++++++++++++++++++++++++++++++++++++
 include/linux/tsm.h       |  28 ++-
 3 files changed, 390 insertions(+), 1 deletion(-)

-- 
2.42.0


---

subject: [RFC PATCH v1 1/4] tsm: Runtime measurement register support
author: Samuel Ortiz <sameo@rivosinc.com>
date: Sun, 14 Jan 2024 23:35:27 +0100
message_id: 20240114223532.290550-2-sameo@rivosinc.com
in_reply_to: 20240114223532.290550-1-sameo@rivosinc.com
references: <20240114223532.290550-1-sameo@rivosinc.com>
mailing_list: <linux-coco.lists.linux.dev>

Some confidential computing architecture (Intel TDX, ARM-CCA, RISC-V
CoVE) provide the TVM (confidential computing guest) with a set of
runtime measurement registers (RTMR). TVMs can extend those registers
with their measurements at runtime, i.e. after the TVM initial
measurements are finalized and the TVM actually runs.

RTMRs are separated from the initial measurement registers set, and TSMs
typically includes RTMR values into a distinct section of their signed
attestion reports.

We add support for extending and reading a TSM runtime measurement
registers by extending the TSM ops structure with resp. an rtmr_extend()
and an rtmr_read() function pointers. TSM providers/backends will
implement those ops if they are capable of exposing RTMRs to their
TVMs. This capability is now described by a tsm_capabilites structure,
passed by the TSM provider to the TSM framework at registration time.

TVMs can configure, extend and read RTMRs from the configfs-tsm interface.

Signed-off-by: Samuel Ortiz <sameo@rivosinc.com>

--- diffstat / below-cut notes ---
drivers/virt/coco/tsm.c | 80 +++++++++++++++++++++++++++++++++++++++++
 include/linux/tsm.h     | 28 ++++++++++++++-
 2 files changed, 107 insertions(+), 1 deletion(-)


---

subject: [RFC PATCH v1 2/4] tsm: Add RTMRs to the configfs-tsm hierarchy
author: Samuel Ortiz <sameo@rivosinc.com>
date: Sun, 14 Jan 2024 23:35:28 +0100
message_id: 20240114223532.290550-3-sameo@rivosinc.com
in_reply_to: 20240114223532.290550-1-sameo@rivosinc.com
references: <20240114223532.290550-1-sameo@rivosinc.com>
mailing_list: <linux-coco.lists.linux.dev>

RTMRs are defined and managed by their corresponding TSM provider. As
such, they can be configured through the TSM configfs root.

An additional `rtmrs` directory is added by default under the `tsm` one,
where each supported RTMR can be configured:

mkdir /sys/kernel/config/tsm/rtmrs/rtmr0
echo 0 > /sys/kernel/config/tsm/rtmrs/rtmr0/index

An RTMR can not be extended nor read before its configured by assigning
it an index. It is the TSM backend responsibility and choice to map that
index to a hardware RTMR.

Signed-off-by: Samuel Ortiz <sameo@rivosinc.com>

--- diffstat / below-cut notes ---
drivers/virt/coco/tsm.c | 164 ++++++++++++++++++++++++++++++++++++++++
 1 file changed, 164 insertions(+)


---

subject: [RFC PATCH v1 3/4] tsm: Allow for mapping RTMRs to TCG TPM PCRs
author: Samuel Ortiz <sameo@rivosinc.com>
date: Sun, 14 Jan 2024 23:35:29 +0100
message_id: 20240114223532.290550-4-sameo@rivosinc.com
in_reply_to: 20240114223532.290550-1-sameo@rivosinc.com
references: <20240114223532.290550-1-sameo@rivosinc.com>
mailing_list: <linux-coco.lists.linux.dev>

Many user space and internal kernel subsystems (e.g. the Linux IMA)
expect a Root of Trust for Storage (RTS) that allows for extending
and reading measurement registers that are compatible with the TCG TPM
PCRs layout, e.g. a TPM. In order to allow those components to
alternatively use a platform TSM as their RTS, a TVM could map the
available RTMRs to one or more TCG TPM PCRs. Once configured, those PCR
to RTMR mappings give the kernel TSM layer all the necessary information
to be a RTS for e.g. the Linux IMA or any other components that expects
a TCG compliant TPM PCRs layout.

TPM PCR mappings are configured through configfs:

// Create and configure 2 RTMRs
mkdir /sys/kernel/config/tsm/rtmrs/rtmr0
mkdir /sys/kernel/config/tsm/rtmrs/rtmr1
echo 0 > /sys/kernel/config/tsm/rtmrs/rtmr0/index
echo 1 > /sys/kernel/config/tsm/rtmrs/rtmr1/index

// Map RTMR 0 to PCRs 4, 5, 6, 7 and 8
echo 4-8 > /sys/kernel/config/tsm/rtmrs/rtmr0/tcg_map

// Map RTMR 1 to PCRs 16, 17 and 18
echo 16-18 > /sys/kernel/config/tsm/rtmrs/rtmr1/tcg_map

Signed-off-by: Samuel Ortiz <sameo@rivosinc.com>

--- diffstat / below-cut notes ---
drivers/virt/coco/tsm.c | 60 +++++++++++++++++++++++++++++++++++++++++
 1 file changed, 60 insertions(+)


---

subject: [RFC PATCH v1 4/4] tsm: Allow for extending and reading configured RTMRs
author: Samuel Ortiz <sameo@rivosinc.com>
date: Sun, 14 Jan 2024 23:35:30 +0100
message_id: 20240114223532.290550-5-sameo@rivosinc.com
in_reply_to: 20240114223532.290550-1-sameo@rivosinc.com
references: <20240114223532.290550-1-sameo@rivosinc.com>
mailing_list: <linux-coco.lists.linux.dev>

The whole purpose of TSM supported RTMRs is for userspace to extend them
with runtime measurements and to read them back.

This can be done through a binary configfs attribute for each RTMR:

rtmr0=/sys/kernel/config/tsm/rtmrs/rtmr0
mkdir $rtmr0
echo 0 > $rtmr0/index
dd if=software_layer_digest > $rtmr0/digest
hexdump $rtmr0/digest

An RTMR digest can not be extended or read before the RTMR is configured
by assigning it an index.

Signed-off-by: Samuel Ortiz <sameo@rivosinc.com>

--- diffstat / below-cut notes ---
drivers/virt/coco/Kconfig |  1 +
 drivers/virt/coco/tsm.c   | 58 +++++++++++++++++++++++++++++++++++++++
 2 files changed, 59 insertions(+)
