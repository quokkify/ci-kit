import type { Command, Plugin, Reporter } from '@quokkify/ci-plugin-api';

export interface Registry {
  command(path: string): Command | undefined;
  reporter(id: string): Reporter | undefined;
}

function checkName(value: string): void {
  if (typeof value !== 'string' || !value.trim() || value !== value.trim()) {
    throw new Error('Invalid plugin or capability metadata');
  }
}

export function register(plugins: readonly Plugin[]): Registry {
  const ids = new Set<string>();
  const commands = new Map<string, Command>();
  const reporters = new Map<string, Reporter>();
  for (const plugin of plugins) {
    if (plugin.apiMajor !== 1) throw new Error('Unsupported API major');
    checkName(plugin.id);
    checkName(plugin.version);
    if (ids.has(plugin.id)) throw new Error('Duplicate plugin ID');
    ids.add(plugin.id);
    for (const capability of plugin.capabilities) {
      switch (capability.type) {
        case 'command': {
          const { path, produces, execute } = capability;
          checkName(path);
          checkName(produces);
          if (commands.has(path)) throw new Error('Duplicate command path');
          if (typeof execute !== 'function') throw new Error('Invalid command handler');
          commands.set(path, Object.freeze({ type: 'command', path, produces, execute: execute.bind(capability) }));
          break;
        }
        case 'reporter': {
          const { id, accepts, render } = capability;
          checkName(id);
          checkName(accepts);
          if (reporters.has(id)) throw new Error('Duplicate reporter ID');
          if (typeof render !== 'function') throw new Error('Invalid reporter handler');
          reporters.set(id, Object.freeze({ type: 'reporter', id, accepts, render: render.bind(capability) }));
          break;
        }
        default:
          throw new Error('Unsupported capability');
      }
    }
  }
  return Object.freeze({
    command: (path: string) => commands.get(path),
    reporter: (id: string) => reporters.get(id),
  });
}
