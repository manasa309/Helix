import React, { useState } from "react";
import "@/App.css";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import DNASequenceIdentifier from "./components/DNASequenceIdentifier";

function App() {
  return (
    <div className="App">
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<DNASequenceIdentifier />} />
        </Routes>
      </BrowserRouter>
    </div>
  );
}

export default App;