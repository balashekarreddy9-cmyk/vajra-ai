import { CommonModule } from '@angular/common';
import { Component, ElementRef, EventEmitter, HostListener, Output, ViewChild } from '@angular/core';
import { apiFetch } from './api';
import { trapDialogFocus } from './dialog-focus';

interface ConversationSummary {
  id: string;
  agent_id: string;
  updated_at: string;
  last_role: 'user' | 'assistant';
  preview: string;
}

@Component({
  selector: 'app-conversation-history',
  imports: [CommonModule],
  templateUrl: './conversation-history.html',
  styleUrl: './conversation-history.css',
})
export class ConversationHistoryComponent {
  @Output() readonly selected = new EventEmitter<{ id: string; agentId: string }>();
  @ViewChild('dialog') private dialog?: ElementRef<HTMLElement>;

  isOpen = false;
  isLoading = false;
  conversations: ConversationSummary[] = [];
  errorMessage = '';
  private trigger: HTMLElement | null = null;

  @HostListener('document:keydown', ['$event'])
  handleDialogKeydown(event: KeyboardEvent): void {
    if (!this.isOpen) {
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      this.close();
      return;
    }
    if (event.key === 'Tab') {
      trapDialogFocus(event, this.dialog?.nativeElement);
    }
  }

  async open(): Promise<void> {
    this.trigger = document.activeElement as HTMLElement | null;
    this.isOpen = true;
    setTimeout(() => this.dialog?.nativeElement.focus());
    this.isLoading = true;
    this.errorMessage = '';
    try {
      const response = await apiFetch('/api/conversations');
      if (!response.ok) {
        throw new Error(await this.readError(response));
      }
      this.conversations = (await response.json()) as ConversationSummary[];
    } catch (error) {
      this.errorMessage = error instanceof Error ? error.message : 'Could not load conversation history.';
    } finally {
      this.isLoading = false;
    }
  }

  close(): void {
    this.isOpen = false;
    this.trigger?.focus();
    this.trigger = null;
  }

  select(conversation: ConversationSummary): void {
    this.selected.emit({ id: conversation.id, agentId: conversation.agent_id });
    this.close();
  }

  agentName(agentId: string): string {
    const names: Record<string, string> = {
      bridge: 'Atlas',
      aura: 'Aura',
      architect: 'Bolt',
      qa: 'Trace',
    };
    return names[agentId] ?? 'Agent';
  }

  formatTime(value: string): string {
    const date = new Date(value);
    return Number.isNaN(date.getTime())
      ? 'saved'
      : date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
  }

  private async readError(response: Response): Promise<string> {
    try {
      const payload = (await response.json()) as { detail?: string };
      return payload.detail ?? `Request failed (${response.status}).`;
    } catch {
      return `Request failed (${response.status}).`;
    }
  }
}
