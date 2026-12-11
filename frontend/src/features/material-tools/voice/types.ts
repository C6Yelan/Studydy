/**
 * 語音小幫手的對話、回合與逐句音訊型別（只有型別）。
 *
 * 關係：由 VoicePanel.tsx、VoiceAnswerAudio.tsx、answerSources.ts 使用；證據型別取自 api/contracts.ts。
 */
import type { EvidenceView, PodcastContext } from '../../../api/contracts';
export type Conversation = {conversation_id:string; material_id:string; knowledge_structure_revision:string;title:string;created_at:string};
export type VoiceSentence = {index:number;text:string;status:"pending"|"running"|"ready"|"failed"|"cancelled";audio_url:string|null;duration_seconds:number|null};
export type VoiceTurn = {stage?:"retrieval"|"answering"|"checking"|"tts_queued"|"tts_synthesizing"|"completed"|"failed"|"cancelled"|null;audio_sentences?:VoiceSentence[];context?:PodcastContext|null;mode:'text'|'voice';turn_id:string;question:string;answer:null|{schema:'material-answer/v3';paragraphs:{text:string;citation_ids:string[]}[];text:string;supported:boolean;question_interpretation?:{original:string;used:string};citations:{passage_id:string;text:string;evidence:EvidenceView[]}[]};status:string;error_code:string|null;audio_url:string|null};
export type VoiceView = Conversation & {is_current_revision:boolean;source_resolver:string;turns:VoiceTurn[]};
