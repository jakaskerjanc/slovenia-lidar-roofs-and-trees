# Many parts at once on Azure: design

28 December 2026. Asked for: about 50 containers with 1 core and 2 GB on Azure Container Apps, a published image, storage for plan and results,
and results copied here from the storage. How to use it is in the [running it](running.md).

## How it works

- **One run for each part.** Azure does not number the containers of a job, so `azure.sh` starts the job 50 times with `--part 1/50` and so on.
  A queue would spread the work more evenly, but needs another service; `--part` was there. `start` refuses while runs are going, as two
  runs of one part would do the same chunks twice.
- **A file share, mounted as a folder.** The program then needs nothing from Azure, and `--share` works with any network drive.
- **Work stays on the container's own disk**, as locks do not hold over a network. Only finished chunks are copied, `chunk.json` last, and
  without it a chunk does not count. A container that breaks off loses only the chunk it was at.

## Found on the way

- A student subscription may have one Container Apps environment in all regions together, whatever the quota page says. The one of another project, in
  France, is shared; a mount named `roofs` is all that is added to it. Its limit is 100 cores.
- Starting a job with other arguments replaces its containers. The mount cannot be named there, but is kept.
- The container sees all cores of its host, hence `--jobs 1`. It also sees the host's free disk and not its own limit of 4 GB, so the check for free
  disk does not help there. The clouds of a chunk take about a quarter
  of what is fetched for it, so 2 to 3 GB for the largest, by estimate.

- A dense square did not fit in 2 GB: 547_157 in Maribor has 25 million points and took 2.2 GB, so its chunk was killed at the same place three
  times. Points are now kept as the whole numbers of the scan file and handled in pieces: 0.7 GB, with the same bytes as a result.
- A container that is killed says nothing and starts with the same chunk again. So a note is put on the share when a chunk is begun, and a
  chunk with such a note comes last.

- Python kept part of the memory of each square, which adds up over a chunk. `MALLOC_MMAP_THRESHOLD_` in the Dockerfile makes it give the memory back.
- Azure moved one container to another machine in the middle of a chunk. It went on with its other chunks by itself.

## Tried

On 28 December 2026, in France, 50 containers at once did 160 chunks with about 208,000 buildings; no chunk failed. It was then stopped on purpose.

- About 19 container hours, some 2 dollars at list prices. The whole country would be 10 to 15 dollars and about three hours.
- About 7 MB/s for each container when all are at work, 10 MB/s when only a few are.
- The largest chunk by download, Maribor with 17,287 buildings, took 68 minutes: 14 for the scan, 53 for Roofer, 1 for the rest. It ran with the points in
  pieces, but before the memory of squares was given back, and came close to 2 GB. No chunk that large has been done with both yet.
- The new code gives the same bytes: seen on two small chunks, and on the clouds of the dense square.
