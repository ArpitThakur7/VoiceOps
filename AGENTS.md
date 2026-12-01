# VoiceOps development

Implement the phase requested by the user. Phase one is the local browser speech loop.
Use local inference and free dependencies. Keep models, recordings, credentials, environments,
and runtime binaries out of Git. The user requested a commit and GitHub push after each
completed implementation section. Check the change before committing and report any failed push.
Maintain docs/progress.md with completed sections, verification, and remaining limitations.

The target development computer is Windows with 16 GB RAM and an RTX 4050 with 6 GB VRAM.
Use Python asyncio for transport and run blocking inference off the event loop.
