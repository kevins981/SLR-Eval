subject: [RFC PATCH 0/5] Introduce erofs shared domain
author: Jia Zhu <zhujia.zj@bytedance.com>
date: Wed, 31 Aug 2022 20:31:20 +0800
message_id: 20220831123125.68693-1-zhujia.zj@bytedance.com
in_reply_to: 
references: 
mailing_list: <linux-fsdevel.vger.kernel.org>

[Kernel Patchset]
===============
Git tree:
	https://github.com/userzj/linux.git zhujia/shared-domain-v1
Git web:
	https://github.com/userzj/linux/tree/zhujia/shared-domain-v1

[Background]
============
In ondemand read mode, we use individual volume to present an erofs
mountpoint, cookies to present bootstrap and data blobs.

In which case, since cookies can't be shared between fscache volumes,
even if the data blobs between different mountpoints are exactly same,
they can't be shared.

[Introduction]
==============
Here we introduce erofs shared domain to resolve above mentioned case.
Several erofs filesystems can belong to one domain, and data blobs can
be shared among these erofs filesystems of same domain.

[Usage]
Users could specify 'domain_id' mount option to create or join into a
domain which reuses the same cookies(blobs).

[Design]
========
1. Use pseudo mnt to manage domain's lifecycle.
2. Use a linked list to maintain & traverse domains.
3. Use pseudo sb to create anonymous inode for recording cookie's info
   and manage cookies lifecycle.

[Flow Path]
===========
1. User specify a new 'domain_id' in mount option.
   1.1 Traverse domain list, compare domain_id with existing domain.[Miss]
   1.2 Create a new domain(volume), add it to domain list.
   1.3 Traverse pseudo sb's inode list, compare cookie name with
       existing cookies.[Miss]
   1.4 Alloc new anonymous inodes and cookies.

2. User specify an existing 'domain_id' in mount option and the data
   blob is existed in domain.
   2.1 Traverse domain list, compare domain_id with existing domain.[Hit]
   2.2 Reuse the domain and increase its refcnt.
   2.3 Traverse pseudo sb's inode list, compare cookie name with
   	   existing cookies.[Hit]
   2.4 Reuse the cookie and increase its refcnt.

[Test]
======
Git web: (More test cases will be added.)
	https://github.com/userzj/demand-read-cachefilesd/tree/shared-domain

Jia Zhu (5):
  erofs: add 'domain_id' mount option for on-demand read sementics
  erofs: introduce fscache-based domain
  erofs: add 'domain_id' prefix when register sysfs
  erofs: remove duplicated unregister_cookie
  erofs: support fscache based shared domain

 fs/erofs/Makefile   |   2 +-
 fs/erofs/domain.c   | 175 ++++++++++++++++++++++++++++++++++++++++++++
 fs/erofs/fscache.c  |  17 ++++-
 fs/erofs/internal.h |  34 ++++++++-
 fs/erofs/super.c    |  45 +++++++++---
 fs/erofs/sysfs.c    |  11 ++-
 6 files changed, 270 insertions(+), 14 deletions(-)
 create mode 100644 fs/erofs/domain.c

-- 
2.20.1


---

subject: [RFC PATCH 1/5] erofs: add 'domain_id' mount option for on-demand read sementics
author: Jia Zhu <zhujia.zj@bytedance.com>
date: Wed, 31 Aug 2022 20:31:21 +0800
message_id: 20220831123125.68693-2-zhujia.zj@bytedance.com
in_reply_to: 20220831123125.68693-1-zhujia.zj@bytedance.com
references: <20220831123125.68693-1-zhujia.zj@bytedance.com>
mailing_list: <linux-fsdevel.vger.kernel.org>

Introduce 'domain_id' mount option to enable shared domain sementics.
In which case, the related cookie is shared if two mountpoints in the
same domain have the same data blob. Users could specify the name of
domain by this mount option.

Signed-off-by: Jia Zhu <zhujia.zj@bytedance.com>

--- diffstat / below-cut notes ---
fs/erofs/internal.h |  1 +
 fs/erofs/super.c    | 17 +++++++++++++++++
 2 files changed, 18 insertions(+)


---

subject: [RFC PATCH 2/5] erofs: introduce fscache-based domain
author: Jia Zhu <zhujia.zj@bytedance.com>
date: Wed, 31 Aug 2022 20:31:22 +0800
message_id: 20220831123125.68693-3-zhujia.zj@bytedance.com
in_reply_to: 20220831123125.68693-1-zhujia.zj@bytedance.com
references: <20220831123125.68693-1-zhujia.zj@bytedance.com>
mailing_list: <linux-fsdevel.vger.kernel.org>

A new fscache-based shared domain mode is going to be introduced for
erofs. In which case, same data blobs in same domain will be shared
and reused to reduce on-disk space usage.

As the first step, we use pseudo mnt to manage and maintain domain's
lifecycle.

The implementation of sharing blobs will be introduced in subsequent
patches.

Signed-off-by: Jia Zhu <zhujia.zj@bytedance.com>

--- diffstat / below-cut notes ---
fs/erofs/Makefile   |   2 +-
 fs/erofs/domain.c   | 115 ++++++++++++++++++++++++++++++++++++++++++++
 fs/erofs/fscache.c  |  10 +++-
 fs/erofs/internal.h |  20 +++++++-
 fs/erofs/super.c    |  17 ++++---
 5 files changed, 154 insertions(+), 10 deletions(-)
 create mode 100644 fs/erofs/domain.c


---

subject: [RFC PATCH 3/5] erofs: add 'domain_id' prefix when register sysfs
author: Jia Zhu <zhujia.zj@bytedance.com>
date: Wed, 31 Aug 2022 20:31:23 +0800
message_id: 20220831123125.68693-4-zhujia.zj@bytedance.com
in_reply_to: 20220831123125.68693-1-zhujia.zj@bytedance.com
references: <20220831123125.68693-1-zhujia.zj@bytedance.com>
mailing_list: <linux-fsdevel.vger.kernel.org>

In shared domain mount procedure, add 'domain_id' prefix to register
sysfs entry. Thus we could distinguish mounts that don't use shared
domain.

Signed-off-by: Jia Zhu <zhujia.zj@bytedance.com>

--- diffstat / below-cut notes ---
fs/erofs/sysfs.c | 11 ++++++++++-
 1 file changed, 10 insertions(+), 1 deletion(-)


---

subject: [RFC PATCH 4/5] erofs: remove duplicated unregister_cookie
author: Jia Zhu <zhujia.zj@bytedance.com>
date: Wed, 31 Aug 2022 20:31:24 +0800
message_id: 20220831123125.68693-5-zhujia.zj@bytedance.com
in_reply_to: 20220831123125.68693-1-zhujia.zj@bytedance.com
references: <20220831123125.68693-1-zhujia.zj@bytedance.com>
mailing_list: <linux-fsdevel.vger.kernel.org>

In erofs umount scenario, erofs_fscache_unregister_cookie() is called
twice in kill_sb() and put_super().

It works for original semantics, cause 'ctx' will be set to NULL in
put_super() and will not be unregister again in kill_sb().
However, in shared domain scenario, we use refcount to maintain the
lifecycle of cookie. Unregister the cookie twice will cause it to be
released early.

Signed-off-by: Jia Zhu <zhujia.zj@bytedance.com>

--- diffstat / below-cut notes ---
fs/erofs/super.c | 1 -
 1 file changed, 1 deletion(-)


---

subject: [RFC PATCH 5/5] erofs: support fscache based shared domain
author: Jia Zhu <zhujia.zj@bytedance.com>
date: Wed, 31 Aug 2022 20:31:25 +0800
message_id: 20220831123125.68693-6-zhujia.zj@bytedance.com
in_reply_to: 20220831123125.68693-1-zhujia.zj@bytedance.com
references: <20220831123125.68693-1-zhujia.zj@bytedance.com>
mailing_list: <linux-fsdevel.vger.kernel.org>

Several erofs filesystems can belong to one domain, and data blobs can
be shared among these erofs filesystems of same domain.

Users could specify domain_id mount option to create or join into a domain.

Signed-off-by: Jia Zhu <zhujia.zj@bytedance.com>

--- diffstat / below-cut notes ---
fs/erofs/domain.c   | 60 +++++++++++++++++++++++++++++++++++++++++++++
 fs/erofs/fscache.c  |  7 ++++++
 fs/erofs/internal.h | 13 ++++++++++
 fs/erofs/super.c    | 10 ++++++--
 4 files changed, 88 insertions(+), 2 deletions(-)
