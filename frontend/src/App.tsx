import React from 'react';
import { CalmAppShell } from './calm-studio/CalmAppShell';
import { FactoryProvider } from './state/useFactoryStore';

export const App: React.FC = () => (
  <FactoryProvider>
    <CalmAppShell />
  </FactoryProvider>
);

export default App;
