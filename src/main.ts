import { bootstrapApplication } from '@angular/platform-browser';
import { appConfig } from './app/app.config';
import { App } from './app/app';
import { consumeOAuthToken } from './app/api';

consumeOAuthToken();
bootstrapApplication(App, appConfig)
  .catch((err) => console.error(err));
