# BTAP Batch

## Background

BTAP Batch is a manager for the BTAP software which allows you to quickly generate archetype buildings based on Canadian codes, and apply common energy conservation measures to explore design package performance. BTAP calculates energy, NECB Tier performance, operational carbon and relative capital costs for all scenarios where possible.

Some unique features of BTAP:

* NECB Rulesets allow quick generation of NECB models for all locations and NaturalGas, Electricity and HP baseline systems.
* Dynamic costing that automatically accounts for load/sizing change costs for heating and cooling equipment using RSMeans data.
* Operational GHG accounting using rate from [Portolio Manager 2020](https://github.com/NatLabRockies/openstudio-standards/blob/master/lib/openstudio-standards/standards/necb/common/btap_data.rb#L1899).
* Utility costs using Canada Energy Board 2021 [rates](https://github.com/NatLabRockies/openstudio-standards/blob/master/lib/openstudio-standards/standards/necb/common/neb_end_use_prices.csv).

The most common used cases for BTAP is to:

* Quickly generate NECB archetypes for 2011 through 2020 for any building type and location.
* Examine the cost/performance of the National Energy Code for buildings in all location in Canada.
* Examine cost-effective design pathways to high performance buildings.

BTAP data can also be used to generate beautiful dashboards. For example this
[dashboard](https://public.tableau.com/app/profile/sara.gilani/viz/Solutions_NPV_PercentBetter/DB_Solutions_NPV_PercentBetter) was developed doing a series of BTAP Batch analyses.
![image info](docs/images/solutions_npv_percentbetter.png)

## Costing Support

BTAP will automatically cost most relevant materials, equipment and labour. BTAP Costing will only cost items that have energy impact. It will, for example, cost the wall construction layers, but not the structural components.

Some items that BTAP costs are:

* Labour, Overhead
* Layer Materials in Constructions and fenestration.
* Piping, Ductworks, Headers based on actual geometry of the building. This is required when evaluating forced air vs hydronic solutions.
* Standard HVAC Equipment, Boilers, Chillers, HeatPumps, Service Hot Water.

Some examples of items it will not cost are:

* Internal walls, doors, toilets, structural beams, furniture, etc.

## Interface

BTAP Batch has a command line interface.  You can use the (help) -h switch to reveal all the commands. Here is an example of the help output.

```shell-session
uv run bin/btap_batch.py -h
Usage: btap_batch.py [OPTIONS] COMMAND [ARGS]...

Options:
  --version   Show the version and exit.
  -h, --help  Show this message and exit.

Commands:
  aws-download  Download results from 1 or more analyses performed on...
  aws-kill      This will terminate all aws analyses.
  aws-rm-build  This deletes the job definitions and images on aws for the...
  batch         This will run all the analysis projects in a given folder...
  build         This will build the environment required to run an analysis.
  credits       People that worked on this
  run           This will run an analysis project.
  run-examples  This will run all the analysis projects in the examples...
```

These commands will be made more clear in the workflow examples below.

## Analysis Workflows

* [Optimization](docs/optimization.md): Run a genetic optimization for a fixed number of runs and generations based.
* [Parametric](docs/parametric.md): Run all possible combinations in input file.
* [Elimination](docs/elimination.md): Examine theoretical maximum energy savings from each domain for a given model.
* [Sensitivity](docs/sensitivity.md): Examine the energy and cost effect from each measure selected. (~100 measures)
* [Latin-Hypercube-Sampling](docs/latin_hypercube_sampling.md): Sample the solution space with a given number of simulations
* [Batch](docs/batch.md): When you wish to simply run a few specific building scenarios for comparison.

## Requirements

* Windows 10 Professional version 1909 or greater.
* [Docker](https://docs.docker.com/desktop/install/windows-install/) running on your computer. Ensure that you complete creating the docker-users group on your system.
* [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs Python 3.12 automatically the first time you use `uv run`.
* [Git client](https://git-scm.com/downloads)
* A computer with at least 8GB+ ram and 4 or more cores (8+ threads). Preferably a powerful multi-core computer to run simulations fast locally. (24 core/48 thread with 32GB+)
* [OpenStudio 3.11.0](https://github.com/NatLabRockies/OpenStudio/releases/tag/v3.11.0) (optional) Required to use the OpenStudio App to edit osm files.
* [OpenStudio Application 1.12-rc2](https://github.com/openstudiocoalition/OpenStudioApplication/releases#release-v1.12.0-rc2) (optional) Required to use the OpenStudio App to edit osm files. Note that you will have to make a free account with the OpenStudio Coalition to access the installers.
* Refer to the [costing documentation](costing.md) for how to use costing in BTAP.

### Amazon only

* [AWS CLI version 2 on Windows](https://docs.aws.amazon.com/cli/latest/userguide/install-cliv2-windows.html).
* [Set Up AWS credentials file](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html).

### Docker

Ensure that docker desktop is running on your system. You should see it present in your windows task tray. Then run the following command:

```shell-session
docker run  hello-world
```

You should see the following output.

```shell-session
Unable to find image 'hello-world:latest' locally
latest: Pulling from library/hello-world
c1ec31eb5944: Pull complete
Digest: sha256:d000bc569937abbe195e20322a0bde6b2922d805332fd6d8a68b19f524b7d21d
Status: Downloaded newer image for hello-world:latest

Hello from Docker!
This message shows that your installation appears to be working correctly.
...
```

#### AWS-CLI

To ensure that you have installed AWS-CLI, try to get the version:

```shell-session
aws --version
```

## Setup

Clone the repository as follows:

```shell-session
git clone https://github.com/canmet-energy/btap_batch
```

You must also install [uv](https://docs.astral.sh/uv/getting-started/installation/), which manages Python and its packages.

```shell-session
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Run btap_batch commands with `uv run` from within the btap_batch folder and validate that the help message works:

```shell-session
cd btap_batch
uv run bin\btap_batch.py -h
```

## Configuring BTAP Batch

Before running any analyses, you must create the `build_config.yml` file. This file will tell BTAP:

* How to build the simulation environment.
* Whether to build and do the simulation analysis locally or on AWS.
* What weather files to include in the build environment for your analyses.

You can generate a template of the `build_config.yml` file by trying to build an environment for the first time:

```shell-session
uv run bin\btap_batch.py build
```

Locate the config file and validate that it was created successfully with the following command:

```shell-session
ls $HOME\.btap\config\build_config.yml
```

Modify this file to ensure that the weather files, branches and compute environment selected is what you wish to use for your subsequent analyses.

Build the environment once you have modified the `build_config.yml` file to your liking by running the build command again:

```shell-session
uv run bin/btap_batch.py build
```

Do not cancel this process. Let it run to completion.

Please note that if you wish to update your environment to the latest version of BTAP, or change compute environments, you will have to run the build command again to rebuild your environment.

## Building Type Geometries

BTAP has a array of pre-developed building geometries for building types. These models already have full geometries and
space types assigned to spaces. So you can use these immediately for analysis. However, you can also create your own
building type geometry and space type assignments. More information on geometries is in [here](docs/custom_osm.md).

## Additional Resources

* [Troubleshooting/FAQ](docs/troubleshooting.md)
* [Issues](docs/known_issues.md)
