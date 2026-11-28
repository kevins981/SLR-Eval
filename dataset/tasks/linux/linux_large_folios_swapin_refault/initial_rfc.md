subject: [PATCH 0/4] large folios swap-in: handle refault cases first
author: Barry Song <21cnbao@gmail.com>
date: Tue,  2 Apr 2024 20:32:33 +1300
message_id: 20240402073237.240995-1-21cnbao@gmail.com
in_reply_to: 
references: 
mailing_list: <linux-mm.kvack.org>

From: Barry Song <v-songbaohua@oppo.com>

This patch is extracted from the large folio swapin series[1], focusing
initially on handling the scenario where large folios are found in
the swap cache. This should facilitate code review and enable sooner
inclusion of this portion into the MM tree.

It relies on Ryan's swap-out series[2], leveraging the helper function
swap_pte_batch() introduced by that series.

Presently, do_swap_page only encounters a large folio in the swap
cache before the large folio is released by vmscan. However, the code
should remain equally useful once we support large folio swap-in via
swapin_readahead(). This approach can effectively reduce page faults
and eliminate most redundant checks and early exits for MTE restoration
in recent MTE patchset[3].

The large folio swap-in for SWP_SYNCHRONOUS_IO and swapin_readahead()
will be split into separate patch sets and sent at a later time.

Differences with the original large folios swap-in series
 - collect r-o-b, acked;
 - rename swap_nr_free to swap_free_nr, according to Ryan;
 - limit the maximum kernel stack usage for swap_free_nr, Ryan;
 - add output argument in swap_pte_batch to expose if all entries are
   exclusive
 - many clean refinements, handle the corner case folio's virtual addr
   might not be naturally aligned

[1] https://lore.kernel.org/linux-mm/20240304081348.197341-1-21cnbao@gmail.com/
[2] https://lore.kernel.org/linux-mm/20240327144537.4165578-1-ryan.roberts@arm.com/
[3] https://lore.kernel.org/linux-mm/20240322114136.61386-1-21cnbao@gmail.com/

Barry Song (1):
  mm: swap_pte_batch: add an output argument to reture if all swap
    entries are exclusive

Chuanhua Han (3):
  mm: swap: introduce swap_free_nr() for batched swap_free()
  mm: swap: make should_try_to_free_swap() support large-folio
  mm: swap: entirely map large folios found in swapcache

 include/linux/swap.h |  5 ++++
 mm/internal.h        |  5 +++-
 mm/madvise.c         |  2 +-
 mm/memory.c          | 65 ++++++++++++++++++++++++++++++++++----------
 mm/swapfile.c        | 51 ++++++++++++++++++++++++++++++++++
 5 files changed, 112 insertions(+), 16 deletions(-)

Appendix:

The following program can generate numerous instances where large folios
are hit in the swap cache if we enable 64KiB mTHP,

#echo always > /sys/kernel/mm/transparent_hugepage/hugepages-64kB/enabled

#define DATA_SIZE (128UL * 1024)
#define PAGE_SIZE (4UL * 1024)
#define LARGE_FOLIO_SIZE (64UL * 1024)

static void *write_data(void *addr)
{
	unsigned long i;

	for (i = 0; i < DATA_SIZE; i += PAGE_SIZE)
		memset(addr + i, (char)i, PAGE_SIZE);
}

static void *read_data(void *addr)
{
	unsigned long i;

	for (i = 0; i < DATA_SIZE; i += PAGE_SIZE) {
		if (*((char *)addr + i) != (char)i) {
			perror("mismatched data");
			_exit(-1);
		}
	}
}

static void *pgout_data(void *addr)
{
	madvise(addr, DATA_SIZE, MADV_PAGEOUT);
}

int main(int argc, char **argv)
{
	for (int i = 0; i < 10000; i++) {
		pthread_t tid1, tid2;
		void *addr = mmap(NULL, DATA_SIZE * 2, PROT_READ | PROT_WRITE,
				MAP_ANONYMOUS | MAP_PRIVATE, -1, 0);
		unsigned long aligned_addr = ((unsigned long)addr + LARGE_FOLIO_SIZE) &
				~(LARGE_FOLIO_SIZE - 1);

		if (addr == MAP_FAILED) {
			perror("fail to malloc");
			return -1;
		}

		write_data(aligned_addr);

		if (pthread_create(&tid1, NULL, pgout_data, (void *)aligned_addr)) {
			perror("fail to pthread_create");
			return -1;
		}

		if (pthread_create(&tid2, NULL, read_data, (void *)aligned_addr)) {
			perror("fail to pthread_create");
			return -1;
		}

		pthread_join(tid1, NULL);
		pthread_join(tid2, NULL);
		munmap(addr, DATA_SIZE * 2);
	}

	return 0;
}

-- 
2.34.1


---

subject: [PATCH 1/4] mm: swap: introduce swap_free_nr() for batched swap_free()
author: Barry Song <21cnbao@gmail.com>
date: Tue,  2 Apr 2024 20:32:34 +1300
message_id: 20240402073237.240995-2-21cnbao@gmail.com
in_reply_to: 20240402073237.240995-1-21cnbao@gmail.com
references: <20240402073237.240995-1-21cnbao@gmail.com>
mailing_list: <linux-mm.kvack.org>

From: Chuanhua Han <hanchuanhua@oppo.com>

While swapping in a large folio, we need to free swaps related to the whole
folio. To avoid frequently acquiring and releasing swap locks, it is better
to introduce an API for batched free.

Signed-off-by: Chuanhua Han <hanchuanhua@oppo.com>
Co-developed-by: Barry Song <v-songbaohua@oppo.com>
Signed-off-by: Barry Song <v-songbaohua@oppo.com>

--- diffstat / below-cut notes ---
include/linux/swap.h |  5 +++++
 mm/swapfile.c        | 51 ++++++++++++++++++++++++++++++++++++++++++++
 2 files changed, 56 insertions(+)


---

subject: [PATCH 2/4] mm: swap: make should_try_to_free_swap() support large-folio
author: Barry Song <21cnbao@gmail.com>
date: Tue,  2 Apr 2024 20:32:35 +1300
message_id: 20240402073237.240995-3-21cnbao@gmail.com
in_reply_to: 20240402073237.240995-1-21cnbao@gmail.com
references: <20240402073237.240995-1-21cnbao@gmail.com>
mailing_list: <linux-mm.kvack.org>

From: Chuanhua Han <hanchuanhua@oppo.com>

The function should_try_to_free_swap() operates under the assumption that
swap-in always occurs at the normal page granularity, i.e., folio_nr_pages
= 1. However, in reality, for large folios, add_to_swap_cache() will
invoke folio_ref_add(folio, nr). To accommodate large folio swap-in,
this patch eliminates this assumption.

Signed-off-by: Chuanhua Han <hanchuanhua@oppo.com>
Co-developed-by: Barry Song <v-songbaohua@oppo.com>
Signed-off-by: Barry Song <v-songbaohua@oppo.com>
Acked-by: Chris Li <chrisl@kernel.org>
Reviewed-by: Ryan Roberts <ryan.roberts@arm.com>

--- diffstat / below-cut notes ---
mm/memory.c | 2 +-
 1 file changed, 1 insertion(+), 1 deletion(-)


---

subject: [PATCH 3/4] mm: swap_pte_batch: add an output argument to reture if all swap entries are exclusive
author: Barry Song <21cnbao@gmail.com>
date: Tue,  2 Apr 2024 20:32:36 +1300
message_id: 20240402073237.240995-4-21cnbao@gmail.com
in_reply_to: 20240402073237.240995-1-21cnbao@gmail.com
references: <20240402073237.240995-1-21cnbao@gmail.com>
mailing_list: <linux-mm.kvack.org>

From: Barry Song <v-songbaohua@oppo.com>

Add a boolean argument named any_shared. If any of the swap entries are
non-exclusive, set any_shared to true. The function do_swap_page() can
then utilize this information to determine whether the entire large
folio can be reused.

Signed-off-by: Barry Song <v-songbaohua@oppo.com>

--- diffstat / below-cut notes ---
mm/internal.h | 5 ++++-
 mm/madvise.c  | 2 +-
 mm/memory.c   | 2 +-
 3 files changed, 6 insertions(+), 3 deletions(-)


---

subject: [PATCH 4/4] mm: swap: entirely map large folios found in swapcache
author: Barry Song <21cnbao@gmail.com>
date: Tue,  2 Apr 2024 20:32:37 +1300
message_id: 20240402073237.240995-5-21cnbao@gmail.com
in_reply_to: 20240402073237.240995-1-21cnbao@gmail.com
references: <20240402073237.240995-1-21cnbao@gmail.com>
mailing_list: <linux-mm.kvack.org>

From: Chuanhua Han <hanchuanhua@oppo.com>

When a large folio is found in the swapcache, the current implementation
requires calling do_swap_page() nr_pages times, resulting in nr_pages
page faults. This patch opts to map the entire large folio at once to
minimize page faults. Additionally, redundant checks and early exits
for ARM64 MTE restoring are removed.

Signed-off-by: Chuanhua Han <hanchuanhua@oppo.com>
Co-developed-by: Barry Song <v-songbaohua@oppo.com>
Signed-off-by: Barry Song <v-songbaohua@oppo.com>

--- diffstat / below-cut notes ---
mm/memory.c | 61 ++++++++++++++++++++++++++++++++++++++++++-----------
 1 file changed, 49 insertions(+), 12 deletions(-)
