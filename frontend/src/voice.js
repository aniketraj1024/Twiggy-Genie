// Speech in and out, using the browser's built-in Web Speech API. No audio reaches our server.

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
export const canListen = Boolean(Recognition);
export const canSpeak = "speechSynthesis" in window;

// Listens for one sentence. Returns a function that stops listening.
export function listen({ onText, onEnd, onError }) {
  const recognition = new Recognition();
  recognition.lang = "en-IN"; // also copes with everyday Hinglish
  recognition.interimResults = true;
  recognition.onresult = (event) => {
    const text = [...event.results].map((r) => r[0].transcript).join("");
    onText(text, event.results[event.results.length - 1].isFinal);
  };
  recognition.onerror = (event) => onError(event.error === "not-allowed"
    ? "Please allow the microphone to use voice." : "I couldn't hear that. Please try again.");
  recognition.onend = onEnd;
  recognition.start();
  return () => recognition.stop();
}

export function speak(text) {
  window.speechSynthesis.cancel();
  const plain = text.replace(/\*\*/g, "").replace(/₹(\d+)/g, "$1 rupees").replace(/[⚠️]/g, "");
  const speech = new SpeechSynthesisUtterance(plain);
  speech.lang = /[\u0900-\u097F]/.test(plain) ? "hi-IN" : "en-IN";
  window.speechSynthesis.speak(speech);
}

export const stopSpeaking = () => canSpeak && window.speechSynthesis.cancel();
