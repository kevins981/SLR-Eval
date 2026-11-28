subject: [PATCH 0/3] regulator: Add DT support for regulator-output connectors
author: Zev Weiss <zev@bewilderbeest.net>
date: Sun, 25 Sep 2022 15:03:16 -0700
message_id: 20220925220319.12572-1-zev@bewilderbeest.net
in_reply_to: 
references: 
mailing_list: <devicetree.vger.kernel.org>

Hello,

This series is another attempt at implementing support for
userspace-controlled regulator-supplied power outputs.  This is an
important feature for some kinds of BMC (baseboard management
controller) systems where the BMC provides an operator with manual
control of a set of DC power outputs.

As in a broadly similar patchset that was recently almost merged [0],
this takes the approach of providing support by extending the existing
userspace-consumer regulator driver.  A couple questions about the
userspace-consumer driver came up along the way, however.

First, how (if at all) is it currently being used?  It appears the
last in-tree use of it was removed a bit over two years ago in commit
9d3239147d6d ("ARM: pxa: remove Compulab pxa2xx boards").  Aside from
just adding DT support I've made a couple small tweaks to the driver
in patch 3 that I hope are compatible with any current usage, but
without any extant examples to look at it's kind of hard to say.

Second, how critical is its support for controlling multiple
regulators?  (i.e. its use of regulator_bulk_data and friends instead
of a single struct regulator.)  As far as I can see every in-tree use
of it that's ever existed has used num_supplies = 1.  If it's not
important to retain, patch 1 of this series could be supplanted by one
that instead simplifies the driver slightly by removing that
functionality.

The DT binding added in patch 2 is very similar to one I posted in a
previous patchset that had an R-B from Rob [1], but has had some minor
rewording and gained one new (optional) property.

Laxman, Naresh, Patrick -- please let me know if there are any aspects
of this implementation that would be incompatible with your needs.


Thanks,
Zev

[0] https://lore.kernel.org/all/20220707081826.953449-4-Naresh.Solanki@9elements.com/
[1] https://lore.kernel.org/linux-kernel/20220505232557.10936-2-zev@bewilderbeest.net/

Zev Weiss (3):
  regulator: devres: Add devm_regulator_bulk_get_exclusive()
  dt-bindings: regulator: Add regulator-output binding
  regulator: userspace-consumer: Handle regulator-output DT nodes

 .../bindings/regulator/regulator-output.yaml  | 47 +++++++++++++
 drivers/regulator/core.c                      | 42 +++++++-----
 drivers/regulator/devres.c                    | 66 ++++++++++++++-----
 drivers/regulator/internal.h                  |  2 +
 drivers/regulator/userspace-consumer.c        | 43 ++++++++++--
 include/linux/regulator/consumer.h            |  2 +
 include/linux/regulator/userspace-consumer.h  |  1 +
 7 files changed, 162 insertions(+), 41 deletions(-)
 create mode 100644 Documentation/devicetree/bindings/regulator/regulator-output.yaml

-- 
2.37.3


---

subject: [PATCH 1/3] regulator: devres: Add devm_regulator_bulk_get_exclusive()
author: Zev Weiss <zev@bewilderbeest.net>
date: Sun, 25 Sep 2022 15:03:17 -0700
message_id: 20220925220319.12572-2-zev@bewilderbeest.net
in_reply_to: 20220925220319.12572-1-zev@bewilderbeest.net
references: <20220925220319.12572-1-zev@bewilderbeest.net>
mailing_list: <devicetree.vger.kernel.org>

We had an exclusive variant of the devm_regulator_get() API, but no
corresponding variant for the bulk API; let's add one now.  We add a
generalized version of the existing regulator_bulk_get() function that
additionally takes a get_type parameter and redefine
regulator_bulk_get() in terms of it, then do similarly with
devm_regulator_bulk_get(), and finally add the new
devm_regulator_bulk_get_exclusive().

Signed-off-by: Zev Weiss <zev@bewilderbeest.net>

--- diffstat / below-cut notes ---
drivers/regulator/core.c           | 42 +++++++++++--------
 drivers/regulator/devres.c         | 66 ++++++++++++++++++++++--------
 drivers/regulator/internal.h       |  2 +
 include/linux/regulator/consumer.h |  2 +
 4 files changed, 76 insertions(+), 36 deletions(-)


---

subject: [PATCH 2/3] dt-bindings: regulator: Add regulator-output binding
author: Zev Weiss <zev@bewilderbeest.net>
date: Sun, 25 Sep 2022 15:03:18 -0700
message_id: 20220925220319.12572-3-zev@bewilderbeest.net
in_reply_to: 20220925220319.12572-1-zev@bewilderbeest.net
references: <20220925220319.12572-1-zev@bewilderbeest.net>
mailing_list: <devicetree.vger.kernel.org>

This describes a power output supplied by a regulator, such as a
power outlet on a power distribution unit (PDU).

Signed-off-by: Zev Weiss <zev@bewilderbeest.net>

--- diffstat / below-cut notes ---
.../bindings/regulator/regulator-output.yaml  | 47 +++++++++++++++++++
 1 file changed, 47 insertions(+)
 create mode 100644 Documentation/devicetree/bindings/regulator/regulator-output.yaml


---

subject: [PATCH 3/3] regulator: userspace-consumer: Handle regulator-output DT nodes
author: Zev Weiss <zev@bewilderbeest.net>
date: Sun, 25 Sep 2022 15:03:19 -0700
message_id: 20220925220319.12572-4-zev@bewilderbeest.net
in_reply_to: 20220925220319.12572-1-zev@bewilderbeest.net
references: <20220925220319.12572-1-zev@bewilderbeest.net>
mailing_list: <devicetree.vger.kernel.org>

In addition to adding some fairly simple OF support code, we make some
slight adjustments to the userspace-consumer driver to properly
support use with regulator-output hardware:

 - We now do an exclusive get of the supply regulators so as to
   prevent regulator_init_complete_work from automatically disabling
   them.

 - Instead of assuming that the supply is initially disabled, we now
   query its state to determine the initial value of drvdata->enabled.

Signed-off-by: Zev Weiss <zev@bewilderbeest.net>

--- diffstat / below-cut notes ---
drivers/regulator/userspace-consumer.c       | 43 +++++++++++++++++---
 include/linux/regulator/userspace-consumer.h |  1 +
 2 files changed, 39 insertions(+), 5 deletions(-)
