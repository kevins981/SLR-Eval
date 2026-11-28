subject: [PATCH 0/3] perf arm-spe: Track pid/tid for Arm SPE samples
author: German Gomez <german.gomez@arm.com>
date: Tue,  2 Nov 2021 18:07:36 +0000
message_id: 20211102180739.18049-1-german.gomez@arm.com
in_reply_to: 
references: 
mailing_list: <linux-perf-users.vger.kernel.org>

The following patchset is an iteration on RFC [1] where pid/tid info is
assigned to the Arm SPE synthesized samples. Two methods of tracking
pids are considered: hardware-based (using Arm SPE CONTEXT packets), and
context-switch events (from perf) as fallback.

- Patch #1 enables pid tracking using RECORD_SWITCH* events from perf.
- Patch #2 saves the value of SPE CONTEXT packet to the arm_spe_record
  struct (patch from [2]).
- Patch #3 enables hardware-based pid tracking using SPE CONTEXT packets.

[1] https://lore.kernel.org/lkml/20210916001748.1525291-1-namhyung@kernel.org/
[2] https://www.spinics.net/lists/linux-perf-users/msg12543.html

German Gomez (3):
  perf arm-spe: Track task context switch for cpu-mode events
  perf arm-spe: Save context ID in record
  perf arm-spe: Support hardware-based PID tracing

 tools/perf/arch/arm64/util/arm-spe.c          |   6 +-
 .../util/arm-spe-decoder/arm-spe-decoder.c    |   2 +
 .../util/arm-spe-decoder/arm-spe-decoder.h    |   1 +
 tools/perf/util/arm-spe.c                     | 144 ++++++++++++++----
 4 files changed, 123 insertions(+), 30 deletions(-)

-- 
2.25.1


---

subject: [PATCH 1/3] perf arm-spe: Track task context switch for cpu-mode events
author: German Gomez <german.gomez@arm.com>
date: Tue,  2 Nov 2021 18:07:37 +0000
message_id: 20211102180739.18049-2-german.gomez@arm.com
in_reply_to: 20211102180739.18049-1-german.gomez@arm.com
references: <20211102180739.18049-1-german.gomez@arm.com>
mailing_list: <linux-perf-users.vger.kernel.org>

When perf report synthesize events from ARM SPE data, it refers to
current cpu, pid and tid in the machine.  But there's no place to set
them in the ARM SPE decoder.  I'm seeing all pid/tid is set to -1 and
user symbols are not resolved in the output.

  # perf record -a -e arm_spe_0/ts_enable=1/ sleep 1

  # perf report -q | head
     8.77%     8.77%  :-1      [kernel.kallsyms]  [k] format_decode
     7.02%     7.02%  :-1      [kernel.kallsyms]  [k] seq_printf
     7.02%     7.02%  :-1      [unknown]          [.] 0x0000ffff9f687c34
     5.26%     5.26%  :-1      [kernel.kallsyms]  [k] vsnprintf
     3.51%     3.51%  :-1      [kernel.kallsyms]  [k] string
     3.51%     3.51%  :-1      [unknown]          [.] 0x0000ffff9f66ae20
     3.51%     3.51%  :-1      [unknown]          [.] 0x0000ffff9f670b3c
     3.51%     3.51%  :-1      [unknown]          [.] 0x0000ffff9f67c040
     1.75%     1.75%  :-1      [kernel.kallsyms]  [k] ___cache_free
     1.75%     1.75%  :-1      [kernel.kallsyms]  [k]
__count_memcg_events

Like Intel PT, add context switch records to track task info.  As ARM
SPE support was added later than PERF_RECORD_SWITCH_CPU_WIDE, I think
we can safely set the attr.context_switch bit and use it.

Signed-off-by: Namhyung Kim <namhyung@kernel.org>
Signed-off-by: German Gomez <german.gomez@arm.com>

--- diffstat / below-cut notes ---
tools/perf/arch/arm64/util/arm-spe.c |  6 +++++-
 tools/perf/util/arm-spe.c            | 25 +++++++++++++++++++++++++
 2 files changed, 30 insertions(+), 1 deletion(-)


---

subject: [PATCH 2/3] perf arm-spe: Save context ID in record
author: German Gomez <german.gomez@arm.com>
date: Tue,  2 Nov 2021 18:07:38 +0000
message_id: 20211102180739.18049-3-german.gomez@arm.com
in_reply_to: 20211102180739.18049-1-german.gomez@arm.com
references: <20211102180739.18049-1-german.gomez@arm.com>
mailing_list: <linux-perf-users.vger.kernel.org>

This patch is to save context ID in record, this will be used to set TID
for samples.

Signed-off-by: Leo Yan <leo.yan@linaro.org>
Signed-off-by: James Clark <james.clark@arm.com>
Signed-off-by: German Gomez <german.gomez@arm.com>

--- diffstat / below-cut notes ---
tools/perf/util/arm-spe-decoder/arm-spe-decoder.c | 2 ++
 tools/perf/util/arm-spe-decoder/arm-spe-decoder.h | 1 +
 2 files changed, 3 insertions(+)


---

subject: [PATCH 3/3] perf arm-spe: Support hardware-based PID tracing
author: German Gomez <german.gomez@arm.com>
date: Tue,  2 Nov 2021 18:07:39 +0000
message_id: 20211102180739.18049-4-german.gomez@arm.com
in_reply_to: 20211102180739.18049-1-german.gomez@arm.com
references: <20211102180739.18049-1-german.gomez@arm.com>
mailing_list: <linux-perf-users.vger.kernel.org>

If Arm SPE traces contain CONTEXT packets with PID info, use these
values for tracking pid of samples. Otherwise fall back to using context
switch events and display a message warning the user of possible timing
inaccuracies [1].

[1] https://lore.kernel.org/lkml/f877cfa6-9b25-6445-3806-ca44a4042eaf@arm.com/

Signed-off-by: German Gomez <german.gomez@arm.com>

--- diffstat / below-cut notes ---
tools/perf/util/arm-spe.c | 123 ++++++++++++++++++++++++++++----------
 1 file changed, 92 insertions(+), 31 deletions(-)
