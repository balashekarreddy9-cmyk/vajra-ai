import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Output } from '@angular/core';
import { apiFetch } from './api';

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

  isOpen = false;
  isLoading = false;
  conversations: ConversationSummary[] = [];
  errorMessage = '';

  async open(): Promise<void> {
    this.isOpen = true;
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
