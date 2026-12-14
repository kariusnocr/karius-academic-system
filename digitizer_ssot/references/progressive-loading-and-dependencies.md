# Progressive Loading and Dependency Resolution

Use bootstrap → route → resolve dependencies → load selected skills → expand only on unmet requirements. Resolve required dependencies recursively and reject cycles, missing modules and incompatible versions. Optional dependencies remain unloaded by default. If dynamic loading is unavailable, apply the same selection discipline manually. Global safety and governance rules remain active throughout.
