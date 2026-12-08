# Sources for reporter identity markers

The exact tracker-specific keys below correspond to `IDENTITY_MARKERS` in [fuzzer_markers.py](fuzzer_markers.py). The sources document each reporter's testing activity. A reporter's involvement in compiler fuzzing does not necessarily establish the discovery channel of every bug they report. Attribution of a particular bug to a published fuzzing technique is a separate criterion recorded in [discovery_sources.json](discovery_sources.json).

| Tracker | Normalized reporter key | Reporter | Evidence of testing activity |
|---|---|---|---|
| GCC | `zhendong su` | Zhendong Su | Coauthor of [Finding Deep Compiler Bugs via Guided Stochastic Program Mutation](https://people.inf.ethz.ch/suz/publications/oopsla15-compiler.pdf). |
| GCC | `chengnian sun` | Chengnian Sun | Coauthor of [Finding Deep Compiler Bugs via Guided Stochastic Program Mutation](https://people.inf.ethz.ch/suz/publications/oopsla15-compiler.pdf). |
| GCC | `qirun zhang` | Qirun Zhang | Coauthor of [Skeletal Program Enumeration for Rigorous Compiler Testing](https://helloqirun.github.io/papers/pldi17_qirun.pdf). |
| GCC | `vsevolod livinskii` | Vsevolod Livinskii | Coauthor of the [YARPGen loop-optimization fuzzing paper](https://users.cs.utah.edu/~regehr/pldi23.pdf). |
| GCC | `john regehr` | John Regehr | Coauthor of the [Csmith paper](https://users.cs.utah.edu/~regehr/papers/pldi11-preprint.pdf). |
| GCC | `zdenek sojka` | Zdenek Sojka | In his GCC “Bug reporting” volunteer entry (since 2008), Sojka reports over 1,200 mostly unique and valid bugs. He states that he found most by compiling randomly generated programs with randomly generated compiler flags, using his own code to generate both. GCC also credits him with automated regression testing and bug reporting. [Personal profile, Volunteer Experience → Bug reporting → GCC](https://cz.linkedin.com/in/zdenek-sojka-0a5a1560) · [GCC contributors list](https://gcc.gnu.org/onlinedocs/gcc/Contributors.html) |
| LLVM | `zhendongsu` | Zhendong Su | The [tracker account profile](https://github.com/zhendongsu) identifies Zhendong Su, a coauthor of the [guided stochastic mutation paper](https://people.inf.ethz.ch/suz/publications/oopsla15-compiler.pdf). |
| LLVM | `regehr` | John Regehr | The [tracker account profile](https://github.com/regehr) identifies John Regehr, a coauthor of the [Csmith paper](https://users.cs.utah.edu/~regehr/papers/pldi11-preprint.pdf). |
