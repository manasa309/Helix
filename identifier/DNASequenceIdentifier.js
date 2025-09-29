import React, { useState, useRef } from "react";
import axios from "axios";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Alert, AlertDescription } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Separator } from "./ui/separator";
import { Upload, Search, FileText, Dna, AlertCircle, CheckCircle2 } from "lucide-react";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
const API = `${BACKEND_URL}/api`;

const DNASequenceIdentifier = () => {
  const [file, setFile] = useState(null);
  const [sequence, setSequence] = useState("");
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState(null);
  const [error, setError] = useState("");
  const fileInputRef = useRef(null);

  const handleFileChange = (event) => {
    const selectedFile = event.target.files[0];
    if (selectedFile) {
      setFile(selectedFile);
      setError("");
    }
  };

  const handleSequenceChange = (event) => {
    const value = event.target.value.toUpperCase();
    // Only allow DNA bases (A, T, C, G) and common formatting characters
    const cleanedValue = value.replace(/[^ATCG\s\-\
]/gi, '');
    setSequence(cleanedValue);
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    
    if (!file) {
      setError("Please select a document to upload.");
      return;
    }

    if (!sequence.trim()) {
      setError("Please enter a DNA sequence to search for.");
      return;
    }

    setLoading(true);
    setError("");
    setResults(null);

    try {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("sequence", sequence.trim());

      const response = await axios.post(`${API}/upload-and-search`, formData, {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
      });

      setResults(response.data);
    } catch (err) {
      console.error("Error:", err);
      setError(err.response?.data?.detail || "An error occurred while processing your request.");
    } finally {
      setLoading(false);
    }
  };

  const resetForm = () => {
    setFile(null);
    setSequence("");
    setResults(null);
    setError("");
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const formatSequenceWithBreaks = (seq, breakEvery = 10) => {
    return seq.match(new RegExp(`.{1,${breakEvery}}`, 'g'))?.join(' ') || seq;
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 to-blue-50 py-8 px-4">
      <div className="max-w-4xl mx-auto space-y-8">
        {/* Header */}
        <div className="text-center space-y-4">
          <div className="flex items-center justify-center space-x-3">
            <Dna className="h-10 w-10 text-blue-600" />
            <h1 className="text-4xl font-bold text-slate-800">DNA Sequence Identifier</h1>
          </div>
          <p className="text-lg text-slate-600 max-w-2xl mx-auto">
            Upload documents (Word or PDF) and search for specific DNA sequences with precise matching and context
          </p>
        </div>

        {/* Upload Form */}
        <Card className="shadow-lg border-0 bg-white/80 backdrop-blur-sm" data-testid="upload-form">
          <CardHeader className="pb-4">
            <CardTitle className="flex items-center space-x-2 text-slate-700">
              <Upload className="h-5 w-5" />
              <span>Upload & Search</span>
            </CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-6">
              {/* File Upload */}
              <div className="space-y-2">
                <Label htmlFor="file-upload" className="text-slate-700 font-medium">
                  Document Upload
                </Label>
                <div className="border-2 border-dashed border-slate-300 rounded-lg p-6 hover:border-blue-400 transition-colors">
                  <input
                    ref={fileInputRef}
                    id="file-upload"
                    type="file"
                    accept=".docx,.doc,.pdf"
                    onChange={handleFileChange}
                    className="hidden"
                    data-testid="file-input"
                  />
                  <label
                    htmlFor="file-upload"
                    className="cursor-pointer flex flex-col items-center space-y-2"
                  >
                    <FileText className="h-8 w-8 text-slate-400" />
                    <span className="text-slate-600">
                      {file ? file.name : "Click to upload or drag and drop"}
                    </span>
                    <span className="text-sm text-slate-500">
                      Supports Word documents (.docx, .doc) and PDF files
                    </span>
                  </label>
                </div>
              </div>

              {/* DNA Sequence Input */}
              <div className="space-y-2">
                <Label htmlFor="sequence-input" className="text-slate-700 font-medium">
                  DNA Sequence to Search
                </Label>
                <Input
                  id="sequence-input"
                  type="text"
                  value={sequence}
                  onChange={handleSequenceChange}
                  placeholder="Enter DNA sequence (e.g., ATCGATCG)"
                  className="font-mono tracking-wider text-lg"
                  data-testid="sequence-input"
                />
                <p className="text-sm text-slate-500">
                  Enter the DNA sequence using bases A, T, C, G (spaces and dashes will be ignored)
                </p>
              </div>

              {/* Error Message */}
              {error && (
                <Alert className="border-red-200 bg-red-50" data-testid="error-alert">
                  <AlertCircle className="h-4 w-4 text-red-600" />
                  <AlertDescription className="text-red-700">{error}</AlertDescription>
                </Alert>
              )}

              {/* Submit Button */}
              <div className="flex space-x-3">
                <Button
                  type="submit"
                  disabled={loading || !file || !sequence.trim()}
                  className="flex items-center space-x-2 bg-blue-600 hover:bg-blue-700"
                  data-testid="search-button"
                >
                  {loading ? (
                    <>
                      <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white"></div>
                      <span>Analyzing...</span>
                    </>
                  ) : (
                    <>
                      <Search className="h-4 w-4" />
                      <span>Search Sequence</span>
                    </>
                  )}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  onClick={resetForm}
                  disabled={loading}
                  data-testid="reset-button"
                >
                  Reset
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>

        {/* Results */}
        {results && (
          <Card className="shadow-lg border-0 bg-white/80 backdrop-blur-sm" data-testid="results-card">
            <CardHeader className="pb-4">
              <CardTitle className="flex items-center justify-between">
                <div className="flex items-center space-x-2">
                  <CheckCircle2 className="h-5 w-5 text-green-600" />
                  <span className="text-slate-700">Search Results</span>
                </div>
                <Badge variant="secondary" className="text-lg px-3 py-1" data-testid="match-count">
                  {results.total_matches} matches found
                </Badge>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-6">
              {/* Results Summary */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 p-4 bg-slate-50 rounded-lg">
                <div>
                  <p className="text-sm text-slate-500">File</p>
                  <p className="font-medium text-slate-700">{results.filename}</p>
                </div>
                <div>
                  <p className="text-sm text-slate-500">Search Sequence</p>
                  <p className="font-mono text-slate-700 break-all">
                    {formatSequenceWithBreaks(results.search_sequence)}
                  </p>
                </div>
                <div>
                  <p className="text-sm text-slate-500">Total Matches</p>
                  <p className="text-2xl font-bold text-blue-600">{results.total_matches}</p>
                </div>
              </div>

              {/* Individual Matches */}
              {results.matches.length > 0 && (
                <div className="space-y-4">
                  <h3 className="text-lg font-semibold text-slate-700">Match Details</h3>
                  {results.matches.map((match, index) => (
                    <div key={match.id} className="border rounded-lg p-4 bg-slate-50" data-testid={`match-${index}`}>
                      <div className="flex items-center justify-between mb-3">
                        <Badge variant="outline" className="text-slate-600">
                          Match #{index + 1}
                        </Badge>
                        <span className="text-sm text-slate-500">
                          Position: {match.position}
                        </span>
                      </div>
                      
                      <div className="space-y-2">
                        <div className="font-mono text-sm bg-white p-3 rounded border">
                          <span className="text-slate-400">{formatSequenceWithBreaks(match.context_before)}</span>
                          <span className="bg-yellow-200 text-yellow-800 px-1 rounded font-bold">
                            {formatSequenceWithBreaks(match.sequence)}
                          </span>
                          <span className="text-slate-400">{formatSequenceWithBreaks(match.context_after)}</span>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {results.total_matches === 0 && (
                <Alert className="border-yellow-200 bg-yellow-50">
                  <AlertCircle className="h-4 w-4 text-yellow-600" />
                  <AlertDescription className="text-yellow-700">
                    No matches found for the specified DNA sequence in the uploaded document.
                  </AlertDescription>
                </Alert>
              )}
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
};

export default DNASequenceIdentifier;