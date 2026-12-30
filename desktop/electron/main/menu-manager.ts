import { Menu, type MenuItemConstructorOptions, app } from 'electron';

import { IPC_CHANNELS } from '../preload/ipc-channels';
import type { ElectronMenuCommand } from '../types/electron';
import { getMainWindow } from './window';

function dispatchCommand(command: ElectronMenuCommand): void {
  const win = getMainWindow();
  if (win && !win.isDestroyed()) {
    win.webContents.send(IPC_CHANNELS.APP_MENU_COMMAND, command);
  }
}

export function setupApplicationMenu(): void {
  const isDev = !app.isPackaged;

  const viewSubmenu: MenuItemConstructorOptions[] = [
    { role: 'reload' },
    { role: 'forceReload' },
    ...(isDev ? ([{ role: 'toggleDevTools' }] as MenuItemConstructorOptions[]) : []),
    { type: 'separator' },
    { role: 'resetZoom' },
    { role: 'zoomIn' },
    { role: 'zoomOut' },
    { type: 'separator' },
    { role: 'togglefullscreen' },
  ];

  const navigateSubmenu: MenuItemConstructorOptions[] = [
    {
      label: 'Global Search & Commands',
      accelerator: 'CmdOrCtrl+K',
      click: () => dispatchCommand('command:palette'),
    },
    {
      label: 'Notification Center',
      accelerator: 'CmdOrCtrl+Shift+N',
      click: () => dispatchCommand('command:notifications'),
    },
    { type: 'separator' },
    { label: 'Dashboard', click: () => dispatchCommand('nav:dashboard') },
    { label: 'AI Assistant', click: () => dispatchCommand('nav:assistant') },
    { label: 'Desktop & Files', click: () => dispatchCommand('nav:automations') },
    { label: 'Browser', click: () => dispatchCommand('nav:browser') },
    { label: 'Scheduler', click: () => dispatchCommand('nav:scheduler') },
    { label: 'Integrations', click: () => dispatchCommand('nav:integrations') },
    { label: 'Memory', click: () => dispatchCommand('nav:memory') },
    { label: 'Workflow Intelligence', click: () => dispatchCommand('nav:workflow-intelligence') },
    { label: 'Approvals', click: () => dispatchCommand('nav:approvals') },
    { label: 'Tools', click: () => dispatchCommand('nav:tools') },
    { label: 'History', click: () => dispatchCommand('nav:history') },
    { label: 'Settings', click: () => dispatchCommand('nav:settings') },
  ];

  const template: MenuItemConstructorOptions[] = [
    {
      label: 'File',
      submenu: [{ role: 'quit' }],
    },
    {
      label: 'Edit',
      submenu: [
        { role: 'undo' },
        { role: 'redo' },
        { type: 'separator' },
        { role: 'cut' },
        { role: 'copy' },
        { role: 'paste' },
        { role: 'selectAll' },
      ],
    },
    {
      label: 'Navigate',
      submenu: navigateSubmenu,
    },
    {
      label: 'View',
      submenu: viewSubmenu,
    },
    {
      label: 'Window',
      submenu: [{ role: 'minimize' }, { role: 'close' }],
    },
  ];

  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}
