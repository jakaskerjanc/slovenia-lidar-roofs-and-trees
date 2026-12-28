# Many parts at once on Azure: design

28 December 2026. Asked for: about 50 containers with 1 core and 2 GB on Azure Container Apps, a published image, storage for plan and results,
and results copied here from the storage. How to use it is in the [README](../README.md).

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

## Tried

Three small chunks (169 buildings) in three containers at once: 13 to 15 seconds each, about 10 MB/s. `fetch` brought them here whole.

Not tried: 50 at once.
